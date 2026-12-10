import unittest

from research_app.core.contracts import Page, PageGeometry, RawBlock
from research_app.document.layout import analyze_page


def page(blocks, rotation=0):
    rect = (0., 0., 800., 600.) if rotation in (90, 270) else (0., 0., 600., 800.)
    return Page(1, '', PageGeometry(rotation, (0.,0.,600.,800.), (0.,0.,600.,800.), rect), tuple(blocks))


def block(i, box, kind='text'):
    return RawBlock(i, kind, box, 'text' if kind == 'text' else None)


def columns():
    return [block(i*2+j, (50.+j*265, 100.+i*50, 285.+j*265, 120.+i*50))
            for i in range(4) for j in range(2)]


class LayoutTests(unittest.TestCase):
    def test_two_columns_and_raw_order_preserved(self):
        p = page(columns())
        before = p.blocks
        result = analyze_page(p)
        self.assertEqual(result.gutter, (285.,315.))
        self.assertEqual(result.reading_order, (0,2,4,6,1,3,5,7))
        self.assertEqual(p.blocks, before)

    def test_spanning_title_and_middle_figure(self):
        blocks = columns()+[block(8, (50.,20.,550.,40.)), block(9,(50.,171.,550.,181.),'raster_image')]
        result = analyze_page(page(blocks))
        self.assertEqual(result.reading_order, (8,0,2,1,3,9,4,6,5,7))
        self.assertIn('SPANNING_REGION_ORDER_UNCERTAIN', result.warnings)

    def test_single_column_is_provisional(self):
        result = analyze_page(page([block(1,(50.,90.,550.,110.)),block(0,(50.,30.,550.,50.))]))
        self.assertIsNone(result.gutter)
        self.assertEqual(result.reading_order, (0,1))
        self.assertIn('COLUMN_COUNT_UNDETERMINED', result.warnings)

    def test_table_small_cells_not_column_evidence(self):
        cells = [block(i*4+j,(50.+j*120,100.+i*30,120.+j*120,115.+i*30)) for i in range(8) for j in range(4)]
        self.assertIsNone(analyze_page(page(cells)).gutter)

    def test_rotated_page_same_unrotated_order(self):
        for rotation in (0,90,180,270):
            self.assertEqual(analyze_page(page(columns(),rotation)).reading_order,(0,2,4,6,1,3,5,7))

    def test_empty_invalid_and_duplicate(self):
        self.assertEqual(analyze_page(page([])).reading_order, ())
        result = analyze_page(page([block(0,(1.,1.,1.,2.))]))
        self.assertEqual(result.unresolved,(0,))
        self.assertIn('INVALID_BLOCK_GEOMETRY', result.warnings)
        with self.assertRaises(ValueError):
            analyze_page(page([block(0,(1.,1.,2.,2.))]*2))

    def test_non_overlapping_vertical_columns_not_detected(self):
        blocks = [block(i,(50.,20.+i*20,285.,30.+i*20)) for i in range(4)]
        blocks += [block(i+4,(315.,500.+i*20,550.,510.+i*20)) for i in range(4)]
        self.assertIsNone(analyze_page(page(blocks)).gutter)

    def test_overlapping_spanning_block_is_not_split(self):
        blocks=columns()+[block(8,(50.,90.,550.,110.),'raster_image')]
        result=analyze_page(page(blocks))
        self.assertEqual(set(result.regions[0].block_ordinals),{0,1,8})
        self.assertEqual(sorted(result.reading_order),list(range(9)))
