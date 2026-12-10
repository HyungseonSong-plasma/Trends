"""Regression cases derived from CQ-02 and CQ-04; public interface only."""
import unittest
from dataclasses import replace
from test_layout import block, columns, page
from document.layout import analyze_page


class GutterRegressionTests(unittest.TestCase):
    def test_disjoint_vertical_intervals(self):
        left = [block(i, (50., y, 285., y+10)) for i, y in enumerate((20,40,60,650,670,690))]
        right = [block(i+6, (315., y, 550., y+10)) for i, y in enumerate((250,300,350,400))]
        self.assertIsNone(analyze_page(page(left+right)).gutter)

    def test_overlapping_intervals_count_only_once(self):
        blocks = [block(i*2+j,(50.+j*265,100.,285.+j*265,120.)) for i in range(8) for j in range(2)]
        self.assertIsNone(analyze_page(page(blocks)).gutter)

    def test_wholly_outside_unresolved(self):
        blocks = [replace(b, bbox=(b.bbox[0],b.bbox[1]+900,b.bbox[2],b.bbox[3]+900)) for b in columns()]
        p = page(blocks)
        r = analyze_page(p)
        self.assertIsNone(r.gutter)
        self.assertEqual(r.unresolved, tuple(range(8)))
        self.assertEqual(r.reading_order, ())
        self.assertIn('BLOCK_OUTSIDE_VISIBLE_PAGE',r.warnings)
        self.assertEqual(p.blocks, tuple(blocks))

    def test_partial_outside_not_anchor(self):
        blocks = [block(i*2+j,(-10.+j*325,100.+i*50,225.+j*325,120.+i*50)) for i in range(4) for j in range(2)]
        r = analyze_page(page(blocks))
        self.assertIsNone(r.gutter)
        self.assertEqual(sorted(r.reading_order), list(range(8)))
        self.assertEqual(r.unresolved, ())
        self.assertIn('BLOCK_OUTSIDE_VISIBLE_PAGE',r.warnings)

    def test_boundary_touching_outside(self):
        boxes = [(-10.,20.,0.,40.),(600.,20.,610.,40.),(20.,-10.,40.,0.),(20.,800.,40.,810.)]
        r = analyze_page(page([block(i,b) for i,b in enumerate(boxes)]))
        self.assertEqual(r.unresolved, (0,1,2,3))

    def test_invalid_geometry_and_rotation(self):
        p = page(columns())
        for geometry in (replace(p.geometry, rotation=45), replace(p.geometry, rendered_rect=(0.,0.,0.,800.))):
            with self.assertRaises(ValueError):
                analyze_page(replace(p, geometry=geometry))
        r = analyze_page(page([block(0,(float('nan'),0.,1.,1.)),block(1,(700.,0.,710.,1.))]))
        self.assertEqual(r.unresolved,(0,1))
        self.assertEqual(set(r.warnings),{'INVALID_BLOCK_GEOMETRY','BLOCK_OUTSIDE_VISIBLE_PAGE'})

    def test_scale_and_permutation(self):
        p = page(columns())
        r = analyze_page(p)
        for scale in (.5, 2., 10.):
            g = p.geometry
            def scaled(box): return tuple(x*scale for x in box)
            q = replace(p, geometry=replace(g, rendered_rect=scaled(g.rendered_rect)),
                        blocks=tuple(replace(b,bbox=scaled(b.bbox)) for b in reversed(p.blocks)))
            actual = analyze_page(q)
            self.assertEqual(actual.gutter,scaled(r.gutter))
            self.assertEqual(actual.reading_order,r.reading_order)

    def test_support_threshold_boundary(self):
        for last_height, expected in ((15, None),(16,(285.,315.))):
            blocks = [block(i*2+j,(50.+j*265,100.+i*50,285.+j*265,100.+i*50+(16 if i<3 else last_height)))
                      for i in range(4) for j in range(2)]
            self.assertEqual(analyze_page(page(blocks)).gutter,expected)

    def test_overlapping_barriers_and_one_sided_bands(self):
        blocks = columns()+[block(8,(50.,60.,550.,80.),'raster_image'),
                            block(9,(50.,70.,550.,90.),'raster_image'),
                            block(10,(50.,20.,100.,30.)),
                            block(11,(315.,330.,365.,340.)),
                            block(12,(50.,300.,550.,310.),'raster_image')]
        r = analyze_page(page(blocks))
        self.assertEqual([reg.kind for reg in r.regions],['left','spanning','left','right','spanning','right'])
        self.assertEqual(r.regions[1].block_ordinals,(8,9))
        self.assertEqual(sorted(r.reading_order),list(range(13)))
