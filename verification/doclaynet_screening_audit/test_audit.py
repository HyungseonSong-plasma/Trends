import unittest
from verification.recall_screening.screen import Features
from .runner import failed_predicates,minimal_sets,gate_diagnostic

CONFIG={"max_lines":24,"seed":"strict_or_label","mean_words":1,"blocked":"not_all_blocked","gutter":"all","labels":"at_most_one","id":869}


class ScreeningAuditTests(unittest.TestCase):
    def test_all_blockers_preserved(self):
        f=Features(2,False,False,0,3,2,True)
        self.assertEqual(failed_predicates(f,CONFIG),("seed","mean_words","blocked"))

    def test_minimal_joint_failures(self):
        self.assertEqual(minimal_sets([("seed",),("seed","blocked"),("mean_words","blocked")]),
                         [["seed"],["mean_words","blocked"]])

    def test_single_gate_recovery(self):
        refs=[{"region_id":"r","bbox_1000":[0,0,10,10]}]
        qs=[{"bbox_1000":[0,0,10,10]},{"bbox_1000":[0,0,5,10]}]
        controls,details=gate_diagnostic(refs,qs,[("seed",),("seed","blocked")])
        self.assertEqual(controls["D4"]["covered"],0)
        self.assertEqual(controls["without_seed"]["covered"],1)
        self.assertEqual(details[0]["single_gate_recovery"],["seed"])
        self.assertEqual(controls["without_blocked"]["covered"],0)

    def test_joint_failure_not_single_recovery(self):
        refs=[{"region_id":"r","bbox_1000":[0,0,10,10]}]
        _,details=gate_diagnostic(refs,[{"bbox_1000":[0,0,10,10]}],[("seed","blocked")])
        self.assertEqual(details[0]["single_gate_recovery"],[])
        self.assertEqual(details[0]["minimal_failure_sets"],[["seed","blocked"]])

    def test_negative_page_counts(self):
        controls,details=gate_diagnostic([], [{"bbox_1000":[0,0,10,10]}],[("seed",)])
        self.assertEqual(controls["without_seed"]["candidates"],1)
        self.assertEqual(details,[])

    def test_no_generation_overlap(self):
        _,details=gate_diagnostic([{"region_id":"r","bbox_1000":[0,0,10,10]}],
                                  [{"bbox_1000":[20,20,30,30]}],[()])
        self.assertEqual(details[0]["diagnostic"],"D3_BELOW_THRESHOLD")
        self.assertEqual(details[0]["minimal_failure_sets"],[])


if __name__=="__main__":
    unittest.main()
