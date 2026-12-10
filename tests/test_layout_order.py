"""Physical layout edge cases; expected outputs specified independently."""
import unittest
from dataclasses import replace
from test_layout import block, columns, page
from document.layout import analyze_page


class ReadingOrderTests(unittest.TestCase):
    def test_multi_barrier_conflict_preserved(self):
        blocks = columns()+[block(8,(50.,90.,550.,110.),'raster_image'),
                            block(9,(50.,240.,550.,260.),'raster_image'),
                            block(10,(50.,95.,100.,255.))]
        p = page(blocks)
        r = analyze_page(p)
        self.assertEqual(r.unresolved,(10,))
        self.assertIn('MULTIPLE_SPANNING_REGIONS_UNCERTAIN',r.warnings)
        self.assertEqual(sorted(r.reading_order+r.unresolved),list(range(11)))
        self.assertEqual(p.blocks,tuple(blocks))

    def test_touching_barrier_is_not_overlap(self):
        blocks = columns()+[block(8,(50.,125.,550.,140.),'raster_image'),
                            block(9,(50.,225.,550.,240.),'raster_image'),
                            block(10,(50.,140.,100.,225.))]
        r = analyze_page(page(blocks))
        self.assertEqual(r.unresolved,())
        self.assertEqual(next(reg.kind for reg in r.regions if 10 in reg.block_ordinals),'left')

    def test_partial_crossing_not_barrier(self):
        r = analyze_page(page(columns()+[block(8,(-1.,90.,550.,280.),'raster_image')]))
        self.assertEqual(r.gutter,(285.,315.))
        self.assertEqual(r.reading_order,(0,2,4,6,1,3,5,7,8))
        self.assertEqual(r.regions[-1].kind,'undetermined')
        self.assertIn('PARTIAL_BLOCK_PLACEMENT_UNCERTAIN',r.warnings)
        self.assertNotIn('SPANNING_REGION_ORDER_UNCERTAIN',r.warnings)

    def test_page_edge_tolerance(self):
        for x, spanning in ((-.001,True),(-.00101,False)):
            r = analyze_page(page(columns()+[block(8,(x,90.,550.,110.),'raster_image')]))
            self.assertEqual(any(reg.kind=='spanning' for reg in r.regions),spanning)
            self.assertEqual(sorted(r.reading_order),list(range(9)))

    def test_jitter_and_permutation_scale(self):
        p = page([block(0,(50.,100.,65.,110.)),block(1,(70.,98.,85.,110.))])
        for scale in (.5,1.,2.,10.):
            q = replace(p,blocks=tuple(replace(b,bbox=tuple(v*scale for v in b.bbox)) for b in reversed(p.blocks)),
                        geometry=replace(p.geometry,rendered_rect=tuple(v*scale for v in p.geometry.rendered_rect)))
            r = analyze_page(q)
            self.assertEqual(r.reading_order,(0,1))
            self.assertIn('READING_ORDER_PROVISIONAL',r.warnings)

    def test_horizontal_overlap_retains_top_order(self):
        r = analyze_page(page([block(0,(50.,100.,80.,110.)),block(1,(70.,98.,85.,110.))]))
        self.assertEqual(r.reading_order,(1,0))

    def test_height_disparity_and_nontext(self):
        for kind, top, bottom in (('text',100.,140.),('raster_image',100.,110.)):
            r = analyze_page(page([block(0,(50.,top,65.,bottom),kind),block(1,(70.,98.,85.,110.))]))
            self.assertEqual(r.reading_order,(1,0))

    def test_row_does_not_chain(self):
        r = analyze_page(page([block(0,(100.,100.,110.,110.)),block(1,(80.,102.,90.,112.)),block(2,(60.,104.,70.,114.))]))
        self.assertEqual(r.reading_order,(1,0,2))

    def test_blank_text_and_threshold_boundary(self):
        a = block(0,(50.,100.,65.,110.))
        for top,expected in ((97.5,(0,1)),(97.49,(1,0))):
            b = block(1,(70.,top,85.,top+10.))
            self.assertEqual(analyze_page(page([a,b])).reading_order,expected)
        b = replace(block(1,(70.,98.,85.,108.)),text=' ')
        self.assertEqual(analyze_page(page([a,b])).reading_order,(1,0))

    def test_spanning_touching_intervals_merge(self):
        p = page(columns()+[block(8,(50.,130.,550.,140.),'raster_image'),
                            block(9,(50.,140.,550.,150.),'raster_image'),
                            block(10,(50.,135.,100.,145.))])
        r=analyze_page(p)
        self.assertEqual(r.unresolved,())
        self.assertEqual(set(next(reg.block_ordinals for reg in r.regions if 8 in reg.block_ordinals)),{8,9,10})
