"""Bounded, stratified search of explicitly selected public issue repositories."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.error import HTTPError
import argparse
import json
import re

from .ui_feedback import SCHEMA, repo_name, normalize_issue, github_transport

@dataclass(frozen=True)
class SearchSpec:
    repository: str
    terms: tuple[str, ...]
    quota: int = 10

    def __post_init__(self):
        object.__setattr__(self, "repository", repo_name(self.repository))
        terms = tuple(self.terms)
        if not 1 <= len(terms) <= 5 or any(not isinstance(t,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,59}",t) for t in terms):
            raise ValueError("Use 1-5 literal search terms; qualifiers are not accepted")
        if type(self.quota) is not int or not 1 <= self.quota <= 100:
            raise ValueError("Quota must be in 1..100")
        object.__setattr__(self,"terms",terms)

    @property
    def query(self):
        return f"repo:{self.repository} is:issue " + " ".join('"'+term+'"' for term in self.terms)

    @property
    def path(self):
        return "/search/issues?" + urlencode({"q":self.query,"per_page":self.quota,"page":1})

def collect_search(specs, *, fetch=github_transport, max_requests=60,
                   max_records=200, per_repository=40, collected_at=None, on_report=None):
    """One bounded ranked page per explicit facet, never a representative sample.

    The callback receives eligible raw issues in memory only; the collector
    persists no raw body. It may derive provisional interpretations, not evidence.
    The returned collection conforms to trends.ui-feedback/0.1.
    """
    specs = tuple(specs)
    if not 1 <= len(specs) <= 60 or not all(isinstance(x,SearchSpec) for x in specs):
        raise ValueError("1..60 explicit SearchSpec instances required")
    if len({(s.repository,s.terms) for s in specs})!=len(specs):
        raise ValueError("Duplicate search spec")
    if not (type(max_requests) is int and 1<=max_requests<=200 and
            type(max_records) is int and 1<=max_records<=1000 and
            type(per_repository) is int and 1<=per_repository<=max_records):
        raise ValueError("Invalid collection budget")
    if on_report is not None and not callable(on_report):
        raise ValueError("Callback must be callable")
    now=collected_at or datetime.now(timezone.utc).isoformat()
    confirmed=set(); receipts=[]; excluded=[]; failures=[]; facets=[]
    by_id={}; by_digest={}; seen_ids=set(); repo_count={}; requests=0; stopped=None

    class Stop(Exception): pass
    def get(path):
        nonlocal requests,stopped
        if requests>=max_requests:
            stopped="request_budget_exhausted";raise Stop
        requests+=1
        try: return fetch(path)
        except HTTPError as e:
            if e.code in (403,429):
                stopped=f"http_{e.code}_access_or_rate_limit";raise Stop from e
            raise

    pages=[]
    try:
        for repo in dict.fromkeys(s.repository for s in specs):
            try:
                meta=get("/repos/"+repo)
                if meta.get("private") is not False or meta.get("visibility","public")!="public" or repo_name(meta.get("full_name"))!=repo:
                    raise ValueError("Public repository identity not confirmed")
                confirmed.add(repo)
            except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError) as e:
                failures.append({"repo":repo,"stage":"visibility","reason":type(e).__name__})
        # Round-robin by facet rank, so early facets do not consume the entire
        # budget or a repository's quota before later facets receive a chance.
        for i,s in enumerate(specs):
            facet={"id":f"facet-{i+1:02}","repository":s.repository,"terms":list(s.terms),
                   "quota":s.quota,"returned":0,"accepted":0,"duplicates":0,"excluded":0,"cap_skipped":0,"status":"pending"}
            facets.append(facet)
            if s.repository not in confirmed:
                facet["status"]="repo_unconfirmed";continue
            try:
                page=get(s.path)
                if not isinstance(page,dict) or not isinstance(page.get("items"),list):
                    raise ValueError("Expected search page")
                items=page["items"][:s.quota]
                facet.update(returned=len(items),reported_total=page.get("total_count"),
                             incomplete_results=page.get("incomplete_results"),status="collected")
                pages.append((s,facet,items))
            except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError) as e:
                facet["status"]="error"
                failures.append({"facet":facet["id"],"stage":"search","reason":type(e).__name__})
    except Stop:
        # Normalize every page already retrieved, preserving partial results.
        for facet in facets:
            if facet["status"]=="pending":facet["status"]="not_fetched_budget_or_rate_limit"
    for rank in range(max((len(items) for _,_,items in pages),default=0)):
        for spec,facet,items in pages:
            if rank>=len(items):continue
            if len(receipts)>=max_records or repo_count.get(spec.repository,0)>=per_repository:
                facet["cap_skipped"]+=1;continue
            item=items[rank]
            try:
                receipt,skip=normalize_issue(spec.repository,item,now)
                ident=(receipt or skip)["id"]
                if ident in seen_ids:
                    facet["duplicates"]+=1
                    if ident in by_id and facet["id"] not in by_id[ident]["search_facets"]:
                        by_id[ident]["search_facets"].append(facet["id"])
                    continue
                seen_ids.add(ident)
                if skip:
                    facet["excluded"]+=1;excluded.append({**skip,"search_facet":facet["id"]});continue
                key=receipt["normalized_sha256"]
                if key in by_digest:
                    receipt["duplicate_of"]=by_digest[key]
                    receipt["screening_flags"].append("exact_normalized_duplicate")
                else:by_digest[key]=ident
                receipt["search_facets"]=[facet["id"]]
                receipts.append(receipt);by_id[ident]=receipt;facet["accepted"]+=1
                repo_count[spec.repository]=repo_count.get(spec.repository,0)+1
                if on_report and not receipt["screening_flags"]:
                    try:on_report(item,dict(receipt))
                    except (ValueError,TypeError,KeyError,AttributeError,RuntimeError) as e:
                        failures.append({"id":ident,"stage":"interpretation","reason":type(e).__name__})
            except (ValueError,TypeError,KeyError,AttributeError) as e:
                facet["excluded"]+=1
                failures.append({"facet":facet["id"],"stage":"normalization","reason":type(e).__name__})
    return {"schema":SCHEMA,"collected_at":now,"confirmed_public_repositories":sorted(confirmed),
            "requests":requests,"stopped":stopped,"receipts":receipts,"excluded":excluded,"failures":failures,
            "search":{"facets":facets,"planned_facets":len(specs),"per_repository_cap":per_repository,"max_records":max_records,
                      "sampling":"EXPLICIT_FACET_RANKED_NONRANDOM","coverage":"NOT_EXHAUSTIVE"},
            "notice":"Search matches and reports do not establish confirmed defects or representative prevalence."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan",required=True,help="JSON list of repository, terms, quota")
    p.add_argument("--out",required=True)
    p.add_argument("--max-records",type=int,default=200)
    p.add_argument("--per-repository",type=int,default=40)
    p.add_argument("--max-requests",type=int,default=60)
    args=p.parse_args()
    with open(args.plan,encoding="utf8") as f: specs=[SearchSpec(**x) for x in json.load(f)]
    result=collect_search(specs,max_records=args.max_records,per_repository=args.per_repository,max_requests=args.max_requests)
    with open(args.out,"x",encoding="utf8") as f:json.dump(result,f,indent=2,ensure_ascii=False);f.write("\n")
    return 2 if result["stopped"] or result["failures"] else 0

if __name__=="__main__":raise SystemExit(main())
