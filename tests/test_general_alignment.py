import unittest
from core.contracts import TextFragment
from document.text_geometry import detect_text_grids


class GeneralAlignmentTests(unittest.TestCase):
    def test_mixed_alignment_three_columns(self):
        fs = []
        for i, w in enumerate((8, 20, 12, 24)):
            for j, (lo, hi) in enumerate(((10, 10+w), (60-w/2, 60+w/2), (110-w, 110))):
                fs.append(TextFragment((i, j, 0), (lo, 10+12*i, hi, 20+12*i)))
        result = detect_text_grids(tuple(fs), 200, generalized=True)
        self.assertTrue(all(len(g.rows[0]) == 2 for g in detect_text_grids(tuple(fs), 200)))
        wide = [g for g in result if len(g.rows[0]) == 3]
        self.assertEqual(len(wide), 1)
        self.assertEqual(wide[0].rows, tuple(tuple((i,j,0) for j in range(3)) for i in range(4)))
        self.assertEqual(result, detect_text_grids(tuple(reversed(fs)), 200, generalized=True))

    def test_inconsistent_modes(self):
        fs = []
        for i, (lo, hi) in enumerate(((10, 30), (10, 50), (30, 50))):
            fs.extend((TextFragment((i,0,0),(lo,10+12*i,hi,20+12*i)),
                       TextFragment((i,1,0),(80,10+12*i,90,20+12*i))))
        self.assertEqual(detect_text_grids(tuple(fs), 200, generalized=True), ())
