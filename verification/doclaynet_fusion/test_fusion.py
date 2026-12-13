import unittest
from collections import Counter
from .runner import deficit,sequence_evidence,review_flags,ledger_summary


class FusionTests(unittest.TestCase):
    def test_deficit_categories(self):
        d=deficit(Counter("aa1+"),Counter("a1"))
        self.assertEqual(d,{"page_deficit":2,"absent_categories":{"Sm":1},"insufficient_multiplicity_categories":{"Ll":1}})

    def test_deficit_no_order_dependency(self):
        self.assertEqual(deficit(Counter("aab"),Counter("baa"))["page_deficit"],0)

    def test_sequence_denominator(self):
        row={"metadata":{"coco_width":100,"coco_height":100},"bboxes":[[0,0,20,10]],
             "pdf_cells":[[{"bbox":[0,0,10,10]},{"bbox":[10,0,10,10]}]]}
        s=sequence_evidence(row,0,{(0,0):("MATCHED",[0,0,10,10]),(0,1):("NO_UNIQUE_CONTEXT",None)},(100,100))
        self.assertEqual((s["cells"],s["matched"],s["contained"],s["iou_sum"]),(2,1,1,1))

    def test_review_not_adoption(self):
        r={"category":3,"source_bounds":"VALID","pdf_cohort":"DIAGNOSTIC_ONLY",
           "deficit":{"page_deficit":0},"sequence":{"matched":1,"cells":1,"contained":1}}
        self.assertEqual(review_flags(r),["FORMULA_REFERENCE_REVIEW"])

    def test_blocked_preserved(self):
        r={"category":3,"source_bounds":"INVALID","pdf_cohort":"BLOCKED","deficit":None,"sequence":None}
        self.assertIn("PDF_UNAVAILABLE_FOR_DIAGNOSTIC",review_flags(r))
        self.assertIn("SOURCE_BOUNDS_EXCEPTION",review_flags(r))

    def test_ledger_no_double_count(self):
        r={"role":"positive","pdf_cohort":"DIAGNOSTIC_ONLY","category":3,"cells":2,"source_codepoints":3,
           "review_flags":["FORMULA_REFERENCE_REVIEW"],"source_bounds":"VALID","sequence":{"matched":1,"contained":1},
           "deficit":deficit(Counter("aab"),Counter("a")),"bag":{"status":"TEXT_ONLY_CANDIDATE","geometry_conditioned_composition":{"shared_codepoints":1}},
           "adjacent_line_candidates":[{"status":"DIAGNOSTIC_ONLY"}]}
        s=ledger_summary([r])["positive:DIAGNOSTIC_ONLY:formula"]
        self.assertEqual((s["sequence_matched"],s["bag_candidates"],s["adjacent_candidates"],s["page_deficit"]),(1,1,1,2))


if __name__=="__main__":
    unittest.main()
