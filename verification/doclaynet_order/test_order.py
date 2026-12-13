import unittest
from .runner import classify,adjacent_candidate,line_metadata,order_audit,candidate_summary
from verification.doclaynet_characters.runner import native_lines


def line(text):
    return {"spans":[{"chars":[{"c":c,"bbox":[i*10,0,i*10+10,10]} for i,c in enumerate(text)]}]}


def raw(*lines):
    return {"blocks":[{"lines":[line(t) for t in lines]}]}


class OrderTests(unittest.TestCase):
    def test_partition(self):
        meta=line_metadata(raw("Ax","xB","C"))
        self.assertEqual(classify((0,0,0),(0,1,1),meta),"SAME_LINE_FORWARD")
        self.assertEqual(classify((0,1,1),(0,0,0),meta),"SAME_LINE_REVERSED_OR_OVERLAP")
        self.assertEqual(classify((0,0,0),(1,1,1),meta),"CROSS_LINE_ADJACENT_SAME_BLOCK")
        self.assertEqual(classify((0,0,0),(2,0,0),meta),"CROSS_LINE_NONADJACENT_SAME_BLOCK")
        self.assertEqual(classify((1,1,1),(0,0,0),meta),"CROSS_LINE_REVERSED")
        split=line_metadata({"blocks":[{"lines":[line("A")]},{"lines":[line("B")]}]})
        self.assertEqual(classify((0,0,0),(1,0,0),split),"CROSS_BLOCK_FORWARD")

    def test_exact_adjacent(self):
        r=raw("Ax","xB")
        self.assertEqual(adjacent_candidate(["x","x"],(0,0,0),(1,1,1),native_lines(r),line_metadata(r)),
                         ("EXACT_CANDIDATE",[(0,1,1),(1,0,0)]))

    def test_cross_line_cell_rejected(self):
        r=raw("Ax","xB")
        self.assertEqual(adjacent_candidate(["xx"],(0,0,0),(1,1,1),native_lines(r),line_metadata(r))[0],"CELL_CROSSES_LINE")

    def test_text_mismatch(self):
        r=raw("Ax","zB")
        self.assertEqual(adjacent_candidate(["x","x"],(0,0,0),(1,1,1),native_lines(r),line_metadata(r))[0],"TEXT_MISMATCH")

    def test_glyph_boundary(self):
        r=raw("Aﬁ","B")
        self.assertEqual(adjacent_candidate(["f","i"],(0,0,0),(1,0,0),native_lines(r),line_metadata(r))[0],"GLYPH_BOUNDARY_MISMATCH")

    def test_no_cross_block(self):
        r={"blocks":[{"lines":[line("Ax")]},{"lines":[line("xB")]}]}
        self.assertEqual(adjacent_candidate(["x","x"],(0,0,0),(1,1,1),native_lines(r),line_metadata(r))[0],"INELIGIBLE")

    def test_zero_candidate_metrics(self):
        from collections import Counter
        self.assertIsNone(candidate_summary(Counter())["mean_iou"])


if __name__=="__main__":
    unittest.main()
