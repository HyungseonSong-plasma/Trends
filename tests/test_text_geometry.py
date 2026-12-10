import unittest
from core.contracts import TextFragment
from document.text_geometry import central_gutter, detect_text_grids
from reader.pdf_reader import horizontal_fragments


def fragment(i, box):
    return TextFragment((i, 0, 0), box)


def grid():
    return tuple(fragment(2*i+j, (10+40*j, 10+12*i, 30+40*j, 20+12*i))
                 for i in range(4) for j in range(2))


class TextGeometryTests(unittest.TestCase):
    def test_grid_references(self):
        result, = detect_text_grids(grid(), 150)
        self.assertEqual(result.bbox, (10, 10, 70, 56))
        self.assertEqual(result.rows, tuple(((2*i, 0, 0), (2*i+1, 0, 0)) for i in range(4)))

    def test_order_and_scale(self):
        fs = grid()
        self.assertEqual(detect_text_grids(fs, 150), detect_text_grids(fs[::-1], 150))
        scaled = tuple(TextFragment(f.source, tuple(3*v for v in f.bbox)) for f in fs)
        a, = detect_text_grids(fs, 150)
        b, = detect_text_grids(scaled, 450)
        self.assertEqual(a.rows, b.rows)
        self.assertEqual(tuple(3*v for v in a.bbox), b.bbox)

    def test_short_and_unrelated(self):
        self.assertEqual(detect_text_grids(grid()[:4], 150), ())
        fs = tuple(TextFragment(f.source, (f.bbox[0], f.bbox[1]*10, f.bbox[2], f.bbox[1]*10+10)) for f in grid())
        self.assertEqual(detect_text_grids(fs, 150), ())

    def test_alignment_drift(self):
        fs = tuple(TextFragment(f.source, (f.bbox[0]+4*(i//2), f.bbox[1], f.bbox[2]+4*(i//2), f.bbox[3])) for i,f in enumerate(grid()))
        self.assertEqual(detect_text_grids(fs, 150), ())

    def test_invalid(self):
        with self.assertRaises(ValueError):
            detect_text_grids(grid(), 0)
        with self.assertRaises(ValueError):
            detect_text_grids(grid()+grid(), 150)
        self.assertEqual(detect_text_grids((fragment(0, (0, 0, float('nan'), 1)),), 150), ())

    def test_columns(self):
        fs = tuple(fragment(2*i+j, (10+55*j, 10+12*i, 45+55*j, 20+12*i)) for i in range(4) for j in range(2))
        self.assertEqual(central_gutter(fs, 110, 100), (45, 10, 65, 56))
        shifted = tuple(TextFragment(f.source, (f.bbox[0], f.bbox[1]+(60 if i%2 else 0), f.bbox[2], f.bbox[3]+(60 if i%2 else 0))) for i,f in enumerate(fs))
        self.assertIsNone(central_gutter(shifted, 110, 200))
        self.assertIsNone(central_gutter(fs, 110, 1000))
        with self.assertRaises(ValueError):
            central_gutter(fs, 0, 100)

    def test_rawdict_adapter(self):
        chars = [{'c': c, 'bbox': (x, 1, x+2, 11)} for c,x in [('a',1),(' ',3),('b',5),('c',40)]]
        line = {'dir': (1,0), 'wmode': 0, 'spans': [{'chars': chars}]}
        detail = {'blocks': [{'lines': [line, {**line, 'dir': (0,1)}]}]}
        self.assertEqual(horizontal_fragments(detail), (TextFragment((0,0,0),(1,1,7,11)), TextFragment((0,0,1),(40,1,42,11))))

    def test_outside_and_wide_pairs(self):
        fs = tuple(TextFragment(f.source, (f.bbox[0]+200, f.bbox[1], f.bbox[2]+200, f.bbox[3])) for f in grid())
        self.assertEqual(detect_text_grids(fs, 150), ())
        self.assertEqual(detect_text_grids(grid(), 80), ())
