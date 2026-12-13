import unittest
from verification.recall_screening.screen import Features
from .runner import accepts,page_trials,choose,frontier

BASE={"id":869,"max_lines":24,"seed":"strict_or_label","mean_words":1,"blocked":"not_all_blocked","gutter":"all","labels":"at_most_one"}
ALT={**BASE,"id":1,"max_lines":1,"seed":"all"}


class AdditiveTests(unittest.TestCase):
    def test_baseline_preserved(self):
        f=Features(3,True,True,0,0,0,True)
        self.assertTrue(accepts(f,BASE,ALT))

    def test_seed_recovery(self):
        f=Features(1,False,False,0,0,0,True)
        self.assertTrue(accepts(f,BASE,ALT))
        self.assertFalse(accepts(f,BASE,BASE))

    def test_reference_free_predicate(self):
        import inspect
        self.assertEqual(list(inspect.signature(accepts).parameters),["feature","baseline","alternative"])

    def test_cached_additive_recovery(self):
        refs=[{"region_id":"a","bbox_1000":[0,0,10,10]},{"region_id":"b","bbox_1000":[20,20,30,30]}]
        qs=[{"bbox_1000":r["bbox_1000"]} for r in refs]
        fs=[Features(3,True,True,0,0,0,True),Features(1,False,False,0,0,0,True)]
        space={k:[v] for k,v in ALT.items() if k!="id"}
        base,rs=page_trials(refs,qs,fs,[(),("seed",)],space,[ALT])
        self.assertEqual(base["matched_ids"],{"a"})
        self.assertEqual(rs[0]["matched_ids"],{"a","b"})
        self.assertEqual(rs[0]["recovered"],{"b"})

    def test_selection_preserves_ids_and_cost(self):
        def row(i,n,neg,matched,lost):
            return {"config":{"id":i},"candidates":n,"negative_candidates":neg,"matched":matched,"covered":matched,"lost":lost}
        ts=[row(0,10,0,83,["a"]),row(1,20,3,83,[]),row(2,20,2,83,[]),row(3,19,0,82,[])]
        self.assertEqual(choose(ts,83)["config"]["id"],2)
        self.assertEqual(frontier(ts),[2,3])

    def test_no_full_recovery(self):
        self.assertIsNone(choose([],83))


if __name__=="__main__":
    unittest.main()
