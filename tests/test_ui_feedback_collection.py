import unittest
from urllib.error import HTTPError
from collection.ui_feedback import collect, issue_ref

REPO = "example/app"
def item(n=1, **kw):
    return dict(number=n, html_url=f"https://github.com/{REPO}/issues/{n}",
                title="Save issue", body="Save dialog hangs.", state="open", labels=[], **kw)
def public(repo=REPO):
    return {"full_name": repo, "private": False, "visibility": "public"}

class CollectTests(unittest.TestCase):
    def run_collection(self, items, meta=None, **kwargs):
        def fetch(path):
            return (meta if meta is not None else public()) if path == "/repos/" + REPO else items
        return collect(repositories=[REPO], fetch=fetch, **kwargs)

    def test_receipt_no_raw(self):
        r = self.run_collection([item()])["receipts"][0]
        self.assertEqual(r["status"], "REPORTED_NOT_REPRODUCED")
        self.assertIn("transaction", r["triage_tags"])
        self.assertNotIn("body", r)
        self.assertEqual(len(r["content_sha256"]), 64)

    def test_dedupe(self):
        r = self.run_collection([item(), item(2), item()])
        self.assertEqual(len(r["receipts"]), 2)
        self.assertEqual(r["receipts"][1]["duplicate_of"], r["receipts"][0]["id"])

    def test_pr_excluded(self):
        x = item(pull_request={}); x["html_url"] = f"https://github.com/{REPO}/pull/1"
        self.assertEqual(self.run_collection([x])["excluded"][0]["reason"], "pull_request")

    def test_missing_excluded(self):
        x = item(); x["body"] = None
        self.assertEqual(self.run_collection([x])["excluded"][0]["reason"], "missing_report_text")

    def test_private_gate(self):
        r = self.run_collection([item()], meta={"full_name":REPO,"private":True})
        self.assertFalse(r["receipts"])
        self.assertEqual(r["requests"], 1)

    def test_unknown_visibility_gate(self):
        self.assertFalse(self.run_collection([item()], meta={"full_name":REPO})["receipts"])

    def test_issue_wrong_repo(self):
        x = item(); x["html_url"] = "https://github.com/other/app/issues/1"
        self.assertEqual(len(self.run_collection([x])["failures"]), 1)

    def test_invalid_flag(self):
        x = item(); x["labels"] = [{"name": "r: invalid"}]
        self.assertIn("possibly_invalid", self.run_collection([x])["receipts"][0]["screening_flags"])

    def test_not_planned(self):
        x = item(state_reason="not_planned")
        self.assertIn("not_planned", self.run_collection([x])["receipts"][0]["screening_flags"])

    def test_request_budget(self):
        self.assertEqual(self.run_collection([item()], max_requests=1)["stopped"], "request_budget_exhausted")

    def test_rate_limit(self):
        def fetch(path):
            if path.endswith(REPO): return public()
            raise HTTPError("https://api.github.com"+path, 429, "limited", {}, None)
        result = collect(repositories=[REPO], fetch=fetch)
        self.assertEqual(result["stopped"], "http_429_access_or_rate_limit")

    def test_pagination(self):
        def fetch(path):
            if path.endswith(REPO): return public()
            return [item(1)] if "page=1" in path.split("&") else [item(2)]
        result = collect(repositories=[REPO], fetch=fetch, max_pages=2, per_page=1)
        self.assertEqual(len(result["receipts"]), 2)

    def test_requested_number(self):
        def fetch(path):
            return public() if path.endswith(REPO) else item(2)
        result = collect(issue_urls=[f"https://github.com/{REPO}/issues/1"], fetch=fetch)
        self.assertFalse(result["receipts"])
        self.assertEqual(len(result["failures"]), 1)

    def test_foreign_url(self):
        for url in ("https://elsewhere.com/example/app/issues/1", "https://github.com/example/../issues/1", "https://github.com/example/app/pull/1"):
            with self.assertRaises(ValueError): issue_ref(url)

if __name__ == "__main__":
    unittest.main()
