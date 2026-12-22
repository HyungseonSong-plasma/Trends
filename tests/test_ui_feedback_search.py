import unittest
from collection.ui_feedback_search import SearchSpec,collect_search
from urllib.error import HTTPError

def issue(repo,n,body="A reported problem",**kw):
    return dict(number=n,html_url=f"https://github.com/{repo}/issues/{n}",title=f"Issue {n}",body=body,state="open",labels=[],**kw)
def run(specs,pages,meta=None,**kw):
    def fetch(path):
        if path.startswith('/repos/'):
            repo=path.removeprefix('/repos/')
            return (meta or {}).get(repo,dict(full_name=repo,visibility="public",private=False))
        return {"items":pages[path]}
    return collect_search(specs,fetch=fetch,**kw)

class SearchTests(unittest.TestCase):
    def setUp(self):
        self.a=SearchSpec("Example/App",("focus","keyboard"))
        self.b=SearchSpec("example/app",("validation",))

    def test_literal_query(self):
        self.assertEqual(self.a.query,'repo:example/app is:issue "focus" "keyboard"')
        for term in ('foo" repo:private/repo','repo:evil/repo','is:pr'):
            with self.assertRaises(ValueError):SearchSpec("example/app",(term,))
    def test_facets_and_dedup(self):
        pages={self.a.path:[issue(self.a.repository,1),issue(self.a.repository,2)],
               self.b.path:[issue(self.a.repository,1),issue(self.a.repository,3)]}
        out=run([self.a,self.b],pages)
        self.assertEqual(len(out["receipts"]),3)
        self.assertEqual(out["receipts"][0]["search_facets"],["facet-01","facet-02"])
    def test_round_robin_cap(self):
        pages={self.a.path:[issue(self.a.repository,1),issue(self.a.repository,2)],
               self.b.path:[issue(self.a.repository,3),issue(self.a.repository,4)]}
        out=run([self.a,self.b],pages,max_records=2,per_repository=2)
        self.assertEqual([r["id"] for r in out["receipts"]],["example/app#1","example/app#3"])
    def test_private(self):
        out=run([self.a],{},meta={self.a.repository:dict(full_name=self.a.repository,private=True)})
        self.assertEqual(out["receipts"],[])
        self.assertEqual(out["requests"],1)
    def test_callback_no_raw_storage(self):
        seen=[]
        out=run([self.a],{self.a.path:[issue(self.a.repository,1)]},on_report=lambda i,r:seen.append(i["body"]))
        self.assertEqual(seen,["A reported problem"])
        self.assertNotIn("body",out["receipts"][0])
    def test_wrong_repo(self):
        out=run([self.a],{self.a.path:[issue("elsewhere/app",1)]})
        self.assertEqual(out["receipts"],[])
        self.assertEqual(len(out["failures"]),1)
    def test_rate_limit(self):
        def fetch(path):
            if path.startswith('/repos/'):return dict(full_name=self.a.repository,private=False)
            raise HTTPError("https://api.github.com"+path,429,"limited",{},None)
        self.assertEqual(collect_search([self.a],fetch=fetch)["stopped"],"http_429_access_or_rate_limit")
    def test_partial_results_preserved(self):
        pages={self.a.path:[issue(self.a.repository,1)]}
        out=run([self.a,self.b],pages,max_requests=2)
        self.assertEqual(out["stopped"],"request_budget_exhausted")
        self.assertEqual(len(out["receipts"]),1)
    def test_duplicate_spec(self):
        with self.assertRaises(ValueError):collect_search([self.a,self.a])
    def test_flagged_callback_not_invoked(self):
        x=issue(self.a.repository,1);x["state_reason"]="not_planned"
        seen=[]
        run([self.a],{self.a.path:[x]},on_report=lambda i,r:seen.append(i))
        self.assertFalse(seen)

if __name__=="__main__":unittest.main()
