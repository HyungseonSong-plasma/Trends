import unittest
from .runner import document_key,metadata_record,eligibility,select,evaluate_page
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import Feature


def record(shard,row,doc,h,n=0,role="positive"):
    return {"shard":shard,"row":row,"document_key":document_key(doc),"page_hash":h,"page_no":n,
            "document_category":"scientific_articles","formula_regions":int(role=="positive"),"role":role}


class FreshTests(unittest.TestCase):
    def test_document_identity_normalization(self):
        self.assertEqual(document_key("A/Paper.PDF"),document_key("b\\paper.pdf"))
        self.assertIsNone(document_key(""))

    def test_prior_document_exclusion(self):
        old=record("old",0,"a.pdf","a")
        fresh=record("new",0,"A.PDF","b",1)
        good=record("new",1,"b.pdf","c")
        eligible,rejected,_,_=eligibility([old,fresh,good],{"old"})
        self.assertEqual(eligible,[good])
        self.assertEqual(rejected["PRIOR_PAGE_OR_DOCUMENT"],1)

    def test_duplicate_page_and_locator(self):
        rs=[record("new",0,"a","h"),record("new",1,"b","h"),record("new",2,"c","x"),record("new",3,"c","y")]
        e,c,_,_=eligibility(rs,set())
        self.assertEqual(e,[])
        self.assertEqual(c["DUPLICATE_PAGE_HASH"],2)
        self.assertEqual(c["DUPLICATE_DOCUMENT_PAGE"],2)

    def test_quota_cap_and_determinism(self):
        rs=[record("new",i,"a",str(i),i,"positive") for i in range(5)]+[record("new",5+i,"b",str(5+i),i,"negative") for i in range(5)]
        specs=[{"path":"new","bytes":10}]
        policy={"max_shards":1,"max_shard_bytes":100,"max_pages_per_document":2,"target_each":3}
        a,_,c=select(rs,specs,policy)
        self.assertEqual(c,{"positive":2,"negative":2})
        self.assertEqual(a,select(list(reversed(rs)),specs,policy)[0])

    def test_missing_identity_not_selected(self):
        r=record("new",0,"","a")
        e,c,_,_=eligibility([r],set())
        self.assertEqual(e,[])
        self.assertEqual(c["MISSING_IDENTITY"],1)

    def test_fixed_proposals(self):
        b=(10,10,20,20)
        ref=(0,0,0,0)
        l=Line((0,0),b,frozenset({ref}),None,False,0,True,True,False,(Feature(ref,b,(10,20),"relation"),))
        p=SourcePage("fixture",1,100,100,None,(l,),(),())
        base={"id":869,"max_lines":24,"seed":"strict_or_label","mean_words":1,"blocked":"not_all_blocked","gutter":"all","labels":"at_most_one"}
        controls={"D4":base,"additive":{**base,"id":268,"max_lines":4,"seed":"all","mean_words":2,"blocked":"all"},
                  "band":{"id":0,"gap_scale":0,"max_bands":1}}
        r=evaluate_page(p,[{"region_id":"r","bbox_1000":[100,100,200,200]}],controls)
        self.assertEqual(r["stages"]["INTEGRATED"]["matched"],1)
        self.assertEqual(r["lost_D4_matched_ids"],[])


if __name__=="__main__":
    unittest.main()
