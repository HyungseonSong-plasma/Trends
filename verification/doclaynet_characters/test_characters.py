import unittest
from .runner import compact,native_lines,find_unique,metrics,block_causes


def raw(text):
    return {"blocks":[{"lines":[{"spans":[{"chars":[{"c":c,"bbox":[i*10,0,i*10+10,10]} for i,c in enumerate(text)]}]}]}]}


class CharacterTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(compact("ﬁ  x"),"fix")

    def test_unique(self):
        self.assertEqual(find_unique("ab",native_lines(raw("a b"))),("MATCHED",[0,0,30,10]))
        self.assertEqual(find_unique("ab",native_lines(raw("abab")))[0],"AMBIGUOUS_NATIVE")

    def test_expansion_boundary(self):
        self.assertEqual(find_unique("f",native_lines(raw("ﬁ")))[0],"NO_NATIVE_MATCH")
        self.assertEqual(find_unique("fi",native_lines(raw("ﬁ")))[0],"MATCHED")

    def test_coverage_and_no_geometry_selection(self):
        row={"metadata":{"coco_width":100,"coco_height":100},"category_id":[3],
             "bboxes":[[0,0,20,20]],"pdf_cells":[[{"text":"ab","bbox":[0,0,20,10]}]]}
        self.assertEqual(metrics(row,raw("ab"),(100,100))["formula"]["iou_sum"],1)
        self.assertEqual(metrics(row,raw("abab"),(100,100))["formula"]["AMBIGUOUS_NATIVE"],1)

    def test_block_causes(self):
        self.assertEqual(block_causes({"status":"BLOCKED","rotation":90,"crop_origin":[2,0],"word_count":0}),
                         ["ROTATION","NONZERO_CROP_ORIGIN","NO_NATIVE_WORDS"])


if __name__=="__main__":
    unittest.main()
