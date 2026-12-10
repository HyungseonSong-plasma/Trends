import unittest
from dataclasses import replace

from .text_candidate import Character
from .text_grouping import group_characters


def glyph(i, x, y, size=10, text='A'):
    return Character(i, ord(text), text, False, False, i,
                     (x, y-size*.8, x+size*.5, y+size*.2), (x,y), size, 'Test', 0, 0.)


class GroupingTests(unittest.TestCase):
    def test_two_columns_and_two_rows(self):
        chars = tuple(glyph(i, x, y) for i,(x,y) in enumerate(
            [(5,10),(105,10),(10,10),(110,10),(5,22),(105,22),(10,22),(110,22)]))
        g = group_characters(chars)
        self.assertEqual([l.indices for l in g.lines], [(0,2),(1,3),(4,6),(5,7)])
        self.assertEqual([b.lines for b in g.blocks], [(0,2),(1,3)])
        self.assertEqual(g, group_characters(tuple(reversed(chars))))

    def test_table_cells_separated_by_gap(self):
        g = group_characters(tuple(glyph(i,x,10) for i,x in enumerate([5,10,40,45,100,105])))
        self.assertEqual([l.indices for l in g.lines], [(0,1),(2,3),(4,5)])

    def test_scripts_not_flattened(self):
        g = group_characters((glyph(0,10,20,12,'O'),glyph(1,16,15,8,'+'),glyph(2,16,23,8,'2')))
        self.assertEqual([l.indices for l in g.lines], [(1,), (0,), (2,)])
        self.assertEqual(len(g.blocks), 3)

    def test_generated_missing_rotated_and_mapping_error(self):
        records = (replace(glyph(0,0,10), mapping_error=True),
                   replace(glyph(1,0,10), generated=True, bbox=None),
                   replace(glyph(2,0,10), origin=None),
                   replace(glyph(3,0,10), angle_rad=1.57),
                   replace(glyph(4,0,10), generated=None))
        g = group_characters(records)
        self.assertEqual(g.lines[0].indices,(0,))
        self.assertEqual(g.generated,(1,))
        self.assertEqual(g.unresolved,(2,3,4))

    def test_ambiguous_block_not_joined(self):
        chars = (glyph(0,0,10), glyph(1,0,21), glyph(2,0,27))
        self.assertEqual(len(group_characters(chars).blocks),3)

    def test_empty_duplicate(self):
        self.assertEqual(group_characters(()).lines,())
        c = glyph(0,0,10)
        with self.assertRaises(ValueError):
            group_characters((c,c))


if __name__ == '__main__':
    unittest.main()
