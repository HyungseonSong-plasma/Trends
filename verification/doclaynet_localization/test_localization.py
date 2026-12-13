import unittest
from .runner import diagnose,validate_page
from verification.doclaynet_reference.runner import canonical,digest


def ref(i,box):
    return {"region_id":i,"bbox_1000":box}


def candidate(i,box,kept=True):
    return {"candidate_id":i,"bbox_1000":box,"stages":["D3","D4"] if kept else ["D3"]}


class LocalizationTests(unittest.TestCase):
    def test_three_way_partition(self):
        refs=[ref("a",[0,0,10,10]),ref("b",[20,20,30,30]),ref("c",[40,40,50,50])]
        qs=[candidate("a",[0,0,10,10]),candidate("b",[20,20,30,30],False)]
        out=diagnose(refs,qs)
        self.assertEqual(out["diagnostics"],{"D4_COVERED":1,"D4_REMOVED_ALL_THRESHOLD_CANDIDATES":1,"D3_BELOW_THRESHOLD":1})

    def test_competition_separate_from_coverage(self):
        refs=[ref("a",[0,0,10,10]),ref("b",[0,0,10,10])]
        out=diagnose(refs,[candidate("q",[0,0,10,10])])
        self.assertEqual((out["stages"]["D4"]["covered"],out["stages"]["D4"]["matched"]),(2,1))

    def test_empty_candidates(self):
        out=diagnose([ref("a",[0,0,10,10])],[])
        self.assertEqual(out["regions"][0]["D3"]["best_iou"],0)
        self.assertIsNone(out["regions"][0]["D4"]["best_candidate_id"])

    def test_negative_page_not_false_positive(self):
        out=diagnose([],[candidate("q",[0,0,10,10])])
        self.assertEqual(out["stages"]["D4"]["candidates"],1)
        self.assertEqual(out["annotations"],0)
        self.assertNotIn("fp",out["stages"]["D4"])

    def test_threshold_inclusive(self):
        out=diagnose([ref("a",[0,0,10,10])],[candidate("q",[0,0,5,10])])
        self.assertEqual(out["stages"]["D4"]["covered"],1)

    def test_source_identity_and_stage_guards(self):
        s={"page_id":"p","source":{"pdf_sha256":"sha"},"pdf_points":[100,100],"rotation":0,
           "crop_origin":[0,0],"annotation_role":"negative","formula_regions":[]}
        q={"bbox_1000":[0,0,10,10],"line_refs":[[0,0]],"glyph_refs":[[0,0,0,0]],"stages":["D3"]}
        q["candidate_id"]=digest(canonical(["p",0,q["bbox_1000"],q["line_refs"]]))
        c={"page_id":"p","pdf_sha256":"sha","points":[100,100],"D3":1,"D4":0,"candidates":[q]}
        validate_page(s,c)
        with self.assertRaisesRegex(ValueError,"PDF digest mismatch"):
            validate_page(s,{**c,"pdf_sha256":"wrong"})
        with self.assertRaisesRegex(ValueError,"D4 count mismatch"):
            validate_page(s,{**c,"D4":1})


if __name__=="__main__":
    unittest.main()
