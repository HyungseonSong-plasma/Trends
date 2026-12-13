import unittest
from collections import Counter
from .runner import inventory,native_candidates,source_bags,signature,text_correspondence,composition,region_audit,bag_summary


def raw(*blocks):
    return {"blocks":[{"lines":[{"spans":[{"chars":[{"c":c,"bbox":[i*10,j*10,i*10+10,j*10+10]} for i,c in enumerate(t)]}]} for j,t in enumerate(b)]} for b in blocks]}


def match(texts,r):
    bags=[Counter(t) for t in texts]
    glyphs,lines,blocks=inventory(r)
    return text_correspondence(bags,native_candidates(glyphs,lines,blocks,{signature(b) for b in bags if b}))


class BagTests(unittest.TestCase):
    def test_order_independent(self):
        self.assertEqual(match(["aab"],raw(["aba"]))[0][0],"TEXT_ONLY_CANDIDATE")
        self.assertEqual(match(["ab"],raw(["aab"]))[0][0],"NO_EXACT_NATIVE_BAG")

    def test_duplicate_source(self):
        self.assertEqual(match(["ab","ba"],raw(["ab"]))[0][0],"DUPLICATE_SOURCE_BAG")

    def test_duplicate_native(self):
        self.assertEqual(match(["ab"],raw(["ab"],["ba"]))[0][0],"AMBIGUOUS_NATIVE_BAG")

    def test_overlap_rejected(self):
        m=match(["ab","abc"],raw(["ab"],["c"]))
        self.assertEqual(m[0][0],"GLYPH_COLLISION")
        self.assertEqual(m[1][0],"GLYPH_COLLISION")

    def test_multiset_composition(self):
        self.assertEqual(composition(Counter("aab"),Counter("abc")),
                         {"source_codepoints":3,"native_codepoints":3,"shared_codepoints":2,"missing_codepoints":1,"extra_codepoints":1})

    def test_separate_geometry(self):
        row={"metadata":{"coco_width":100,"coco_height":100},"category_id":[3],"bboxes":[[0,0,20,10]],
             "pdf_cells":[[{"text":"ba","bbox":[0,0,20,10]}]]}
        a,e=region_audit(row,raw(["ab"]),(100,100))
        row["bboxes"]=[[80,80,10,10]]
        b,f=region_audit(row,raw(["ab"]),(100,100))
        self.assertEqual(e[0]["candidate_glyph_ids"],f[0]["candidate_glyph_ids"])
        self.assertEqual(b["formula"]["composition_shared_codepoints"],0)
        self.assertEqual(a["formula"]["candidate_iou_sum"],1)

    def test_empty_summary(self):
        self.assertIsNone(bag_summary(Counter())["candidate_mean_iou"])


if __name__=="__main__":
    unittest.main()
