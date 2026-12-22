"""Bounded, public-only GitHub issue discovery. Reports are not verified defects."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from urllib.parse import urlencode

SCHEMA = "trends.ui-feedback/0.1"
REPO = re.compile(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+")
ISSUE = re.compile(r"https://github\.com/([A-Za-z0-9_-]+/[A-Za-z0-9_.-]+)/issues/([1-9][0-9]*)")
TAGS = {
    "transaction": r"\b(save|discard|unsaved|cancel|revert)\b",
    "navigation": r"\b(navigation|navigate|back|close|exit)\b",
    "selection": r"\b(select|selected|selection|highlight|row)\b",
    "focus": r"\b(focus|keyboard|pointer|tabbing)\b",
    "validation": r"\b(validation|invalid|error|required)\b",
    "feedback": r"\b(dialog|warning|message|feedback|notification)\b",
    "state": r"\b(state|draft|loading|hangs|concurrent|stale)\b",
    "accessibility": r"\b(accessibility|screen reader|aria|keyboard)\b",
}

def repo_name(value):
    if not isinstance(value, str) or not REPO.fullmatch(value) or value.split("/")[1] in (".", ".."):
        raise ValueError("Expected owner/repository")
    return value.lower()

def issue_ref(url):
    match = ISSUE.fullmatch(url) if isinstance(url, str) else None
    if not match:
        raise ValueError("Expected a canonical public GitHub issue URL")
    return repo_name(match[1]), int(match[2])

def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def normalize_issue(repo, item, collected_at):
    if not isinstance(item, dict):
        raise ValueError("Issue object required")
    number = item.get("number")
    if type(number) is not int or number < 1:
        raise ValueError("Positive issue number required")
    ref = f"{repo}#{number}"
    if "pull_request" in item:
        if item.get("html_url", "").lower() != f"https://github.com/{repo.lower()}/pull/{number}":
            raise ValueError("Pull request identity mismatch")
        return None, {"id": ref, "reason": "pull_request"}
    if issue_ref(item.get("html_url")) != (repo_name(repo), number):
        raise ValueError("Issue identity mismatch")
    title, body = item.get("title"), item.get("body")
    if not isinstance(title, str) or not title.strip() or not isinstance(body, str) or not body.strip():
        return None, {"id": ref, "reason": "missing_report_text"}
    if item.get("state") not in ("open", "closed"):
        raise ValueError("Unknown issue state")
    labels = [str(l.get("name", "")) for l in item.get("labels", []) if isinstance(l, dict)]
    flags = []
    for label in labels:
        if re.search(r"(^|[: /_-])(invalid|duplicate)(?:$|[: /_-])", label.lower()):
            flags.append("possibly_" + ("duplicate" if "duplicate" in label.lower() else "invalid"))
    reason = item.get("state_reason")
    if reason in ("not_planned", "duplicate"):
        flags.append(reason)
    text = title + "\n" + body
    tags = sorted(k for k, pattern in TAGS.items() if re.search(pattern, text.lower()))
    return {
        "id": ref, "url": f"https://github.com/{repo}/issues/{number}",
        "state": item["state"], "state_reason": reason,
        "updated_at": item.get("updated_at"), "collected_at": collected_at,
        "content_sha256": digest(json.dumps([title, body], ensure_ascii=False, separators=(",", ":"))),
        "normalized_sha256": digest(" ".join(text.casefold().split())),
        "triage_tags": tags, "screening_flags": sorted(set(flags)),
        "status": "REPORTED_NOT_REPRODUCED",
    }, None

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def github_transport(path):
    # Only paths built below are sent to the official API. Never follow redirects.
    if not (path.startswith("/repos/") or path.startswith("/search/issues?")) or "\r" in path or "\n" in path:
        raise ValueError("Unsupported API path")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Trends-UI-feedback/0.1",
               "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("TRENDS_GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    with build_opener(NoRedirect()).open(Request("https://api.github.com" + path, headers=headers), timeout=20) as response:
        raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("Response exceeds size limit")
        return json.loads(raw)

def collect(*, issue_urls=(), repositories=(), fetch=github_transport,
            max_pages=1, per_page=30, max_requests=60, collected_at=None):
    """Input: explicitly selected public repos or issue URLs.

    Output contains hashes, links, triage labels, errors; no raw report text or authors.
    Duplicate content is retained only as separate provenance, marked and not counted twice.
    """
    if not (1 <= max_pages <= 20 and 1 <= per_page <= 100 and 1 <= max_requests <= 500):
        raise ValueError("Collection limits out of range")
    refs = list(dict.fromkeys(issue_ref(u) for u in issue_urls))
    repos = list(dict.fromkeys(repo_name(r) for r in repositories))
    allowed = list(dict.fromkeys(repos + [r for r, _ in refs]))
    if not allowed:
        raise ValueError("Select one or more repositories or issue URLs")
    now = collected_at or datetime.now(timezone.utc).isoformat()
    receipts, skipped, failures = [], [], []
    seen_ids, seen_digests, confirmed = set(), {}, set()
    requests = 0
    stopped = None

    class Stop(Exception):
        pass

    def get(path):
        nonlocal requests, stopped
        if requests >= max_requests:
            stopped = "request_budget_exhausted"
            raise Stop
        requests += 1
        try:
            return fetch(path)
        except HTTPError as e:
            if e.code in (403, 429):
                stopped = f"http_{e.code}_access_or_rate_limit"
                raise Stop from e
            raise

    def process(repo, item, requested_number=None):
        if requested_number is not None and item.get("number") != requested_number:
            raise ValueError("Requested issue number differs")
        receipt, exclusion = normalize_issue(repo, item, now)
        ident = (receipt or exclusion)["id"]
        if ident in seen_ids:
            return
        seen_ids.add(ident)
        if exclusion:
            skipped.append(exclusion)
            return
        key = receipt["normalized_sha256"]
        if key in seen_digests:
            receipt["duplicate_of"] = seen_digests[key]
            receipt["screening_flags"].append("exact_normalized_duplicate")
        else:
            seen_digests[key] = ident
        receipts.append(receipt)

    def attempt(path, action):
        try:
            action(get(path))
        except Stop:
            raise
        except (ValueError, TypeError, KeyError, AttributeError, OSError, RuntimeError) as e:
            failures.append({"path": path, "reason": type(e).__name__,
                             "http_status": e.code if isinstance(e, HTTPError) else None})

    try:
        for repo in allowed:
            def confirm(meta):
                if meta.get("private") is not False or meta.get("visibility", "public") != "public" or repo_name(meta.get("full_name")) != repo:
                    raise ValueError("Repository is not confirmed public")
                confirmed.add(repo)
            attempt("/repos/" + repo, confirm)
        for repo, number in refs:
            if repo in confirmed:
                attempt(f"/repos/{repo}/issues/{number}", lambda item: process(repo, item, number))
        for repo in repos:
            if repo not in confirmed:
                continue
            for page in range(1, max_pages + 1):
                count = [0]
                def scan(items):
                    if not isinstance(items, list):
                        raise ValueError("Expected issue list")
                    count[0] = len(items)
                    for item in items:
                        try:
                            process(repo, item)
                        except (ValueError, TypeError, KeyError, AttributeError) as e:
                            failures.append({"repo": repo, "page": page, "reason": type(e).__name__})
                query = urlencode({"state": "all", "sort": "updated", "direction": "desc", "per_page": per_page, "page": page})
                attempt(f"/repos/{repo}/issues?{query}", scan)
                if count[0] < per_page:
                    break
    except Stop:
        pass
    return {"schema": SCHEMA, "collected_at": now, "confirmed_public_repositories": sorted(confirmed),
            "requests": requests, "stopped": stopped, "receipts": receipts, "excluded": skipped,
            "failures": failures,
            "notice": "Triage tags are lexical hints. Closed does not establish fixed; reports are not independent reproduction."}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", action="append", default=[])
    p.add_argument("--issue", action="append", default=[])
    p.add_argument("--max-pages", type=int, default=1)
    p.add_argument("--per-page", type=int, default=30)
    p.add_argument("--max-requests", type=int, default=60)
    p.add_argument("--out", required=True)
    args = p.parse_args()
    result = collect(issue_urls=args.issue, repositories=args.repo, max_pages=args.max_pages,
                     per_page=args.per_page, max_requests=args.max_requests)
    with open(args.out, "x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
    return 2 if result["stopped"] or result["failures"] else 0

if __name__ == "__main__":
    raise SystemExit(main())
