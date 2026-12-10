import unittest
from dataclasses import replace

from document.regions import segment_page
from document.layout import analyze_page
from test_layout import block, columns, page


class RegionTests(unittest.TestCase):
    def test_empty(self):
        result = segment_page(page([]))
        self.assertEqual(result.regions, ())
        self.assertEqual(result.layout.unresolved, ())

    def test_gap_boundary_and_bbox(self):
        p = page([block(2, (30, 61, 400, 70)), block(1, (50, 40, 500, 41)),
                  block(0, (40, 10, 450, 20)), block(3, (40, 91, 500, 100))])
        r = segment_page(p)
        self.assertEqual([x.block_ordinals for x in r.regions], [(0, 1, 2), (3,)])
        self.assertEqual(r.regions[0].bbox, (30, 10, 500, 70))
        self.assertEqual(r.layout, analyze_page(p))

    def test_nested_intervals_do_not_reset_bottom(self):
        p = page([block(0, (20, 10, 500, 100)), block(1, (30, 30, 80, 40)),
                  block(2, (30, 110, 90, 120))])
        self.assertEqual(len(segment_page(p).regions), 1)

    def test_parent_isolation(self):
        r = segment_page(page(columns()))
        self.assertEqual(r.layout.gutter, (285., 315.))
        self.assertEqual([x.layout_region_index for x in r.regions], [0]*4+[1]*4)
        self.assertEqual([x.ordinal for x in r.regions], list(range(8)))

    def test_unresolved_and_partial(self):
        p = page([block(0, (10, 10, 10, 20)), block(1, (-20, 10, -5, 20)),
                  block(2, (-10, 40, 30, 60)), block(3, (50, 50, 500, 70))])
        r = segment_page(p)
        self.assertEqual(r.layout.unresolved, (0, 1))
        self.assertEqual([x.block_ordinals for x in r.regions], [(3,), (2,)])
        self.assertEqual(r.regions[1].bbox, (-10, 40, 30, 60))

    def test_rotation(self):
        base = segment_page(page(columns()))
        for rotation in (90, 180, 270):
            self.assertEqual(segment_page(page(columns(), rotation)), base)

    def test_uniform_scaling(self):
        p = page(columns())
        scaled = replace(p, geometry=replace(p.geometry, rendered_rect=(0,0,1200,1600)),
                         blocks=tuple(replace(b, bbox=tuple(2*v for v in b.bbox)) for b in p.blocks))
        a, b = segment_page(p), segment_page(scaled)
        self.assertEqual([r.block_ordinals for r in a.regions], [r.block_ordinals for r in b.regions])
        self.assertEqual([tuple(2*v for v in r.bbox) for r in a.regions], [r.bbox for r in b.regions])

    def test_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            segment_page(page([block(0, (10, 10, 50, 30))]*2))

    def test_order_inside_component(self):
        p = page([block(0, (10, 101, 35, 120)), block(1, (50, 100, 80, 120))])
        r = segment_page(p)
        self.assertEqual(r.layout.reading_order, (0, 1))
        self.assertEqual(r.regions[0].block_ordinals, (0, 1))

    def test_multiple_barrier_conflict_retained(self):
        blocks = columns()+[block(8,(50,90,550,110),'raster_image'),
                            block(9,(50,240,550,260),'raster_image'),
                            block(10,(50,95,100,255))]
        r = segment_page(page(blocks))
        self.assertIn(10,r.layout.unresolved)
        self.assertNotIn(10,[i for region in r.regions for i in region.block_ordinals])
        self.assertEqual(sorted([i for region in r.regions for i in region.block_ordinals]+list(r.layout.unresolved)),list(range(11)))

    def test_horizontal_distance_is_not_semantic_grouping(self):
        # Deliberately documents the vertical-only support limitation.
        p = page([block(0,(10,10,30,20)),block(1,(550,10,580,20))])
        r = segment_page(p)
        self.assertEqual(r.regions[0].block_ordinals,(0,1))
        self.assertIn('COLUMN_COUNT_UNDETERMINED',r.layout.warnings)

    def test_input_permutation_preserves_geometric_components(self):
        p = page(columns())
        self.assertEqual(segment_page(p), segment_page(replace(p, blocks=p.blocks[::-1])))
