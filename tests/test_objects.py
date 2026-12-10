import unittest
from dataclasses import replace
from collections import Counter

from document.objects import detect_page_objects
from document.regions import segment_page
from test_layout import block, columns, page


def grid():
    return [block(i*3+j,(40+j*80,100+i*20,90+j*80,112+i*20))
            for i in range(3) for j in range(3)]


class ObjectTests(unittest.TestCase):
    def test_empty(self):
        r = detect_page_objects(page([]))
        self.assertEqual(r.candidates, ())
        self.assertIn('VECTOR_GRAPHICS_NOT_ASSESSED',r.warnings)

    def test_grid_candidate_not_table(self):
        r = detect_page_objects(page(grid()))
        self.assertEqual([c.kind for c in r.candidates], ['aligned_text_grid'])
        self.assertEqual(r.candidates[0].bbox,(40,100,250,152))
        self.assertIn('TABLE_COLUMN_AMBIGUITY',r.warnings)
        self.assertIn('SEMANTIC_OBJECT_TYPE_UNDETERMINED',r.warnings)

    def test_same_geometry_different_semantics(self):
        a = page(grid())
        b = replace(a,blocks=tuple(replace(x,text='different meaning') for x in a.blocks))
        self.assertEqual(detect_page_objects(a),detect_page_objects(b))

    def test_mixed_raster_text_unknown(self):
        p = page(grid()+[block(9,(300,102,340,145),'raster_image'),
                         block(10,(350,102,400,145),'vector_path'),
                         block(11,(410,102,450,145),'raster_image')])
        r = detect_page_objects(p)
        self.assertEqual(Counter(c.kind for c in r.candidates),
                         Counter(text_group=1,raster_image=2,unknown=1))
        self.assertEqual(r.segmentation,segment_page(p))
        self.assertEqual(Counter(i for c in r.candidates for i in c.block_ordinals),Counter(range(12)))

    def test_unresolved_preserved(self):
        p = page([block(0,(-50,10,-20,30)),block(1,(20,20,20,30)),block(2,(30,30,80,60))])
        r = detect_page_objects(p)
        self.assertEqual(r.segmentation.layout.unresolved,(0,1))
        self.assertEqual(r.candidates[0].block_ordinals,(2,))

    def test_columns_ambiguous_even_if_not_grid(self):
        r = detect_page_objects(page(columns()))
        self.assertIn('TABLE_COLUMN_AMBIGUITY',r.warnings)
        self.assertTrue(all(c.kind=='text_group' for c in r.candidates))

    def test_three_columns_preserved(self):
        p=page([block(i*3+j,(20+j*190,100+i*40,170+j*190,130+i*40)) for i in range(4) for j in range(3)])
        r=detect_page_objects(p)
        self.assertEqual(Counter(i for c in r.candidates for i in c.block_ordinals)+Counter(r.segmentation.layout.unresolved),Counter(range(12)))
        self.assertIn('SEMANTIC_OBJECT_TYPE_UNDETERMINED',r.warnings)

    def test_rotation_permutation_and_scale(self):
        p=page(grid()); a=detect_page_objects(p)
        self.assertEqual(a,detect_page_objects(page(grid()[::-1],90)))
        scaled=replace(p,geometry=replace(p.geometry,rendered_rect=(0,0,1200,1600)),blocks=tuple(replace(b,bbox=tuple(2*v for v in b.bbox)) for b in p.blocks))
        b=detect_page_objects(scaled)
        self.assertEqual([(c.kind,c.block_ordinals,tuple(2*v for v in c.bbox)) for c in a.candidates],[(c.kind,c.block_ordinals,c.bbox) for c in b.candidates])

    def test_multiline_blank_or_unresolved_not_grid(self):
        for change in ({'text':'a\nb'},{'text':' '},{'text':None},{'attributes':{'unresolved':True}}):
            blocks=grid();blocks[0]=replace(blocks[0],**change)
            self.assertEqual(detect_page_objects(page(blocks)).candidates[0].kind,'text_group')

    def test_ragged_overlap_and_misaligned_not_grid(self):
        for blocks in (grid()[:-1],grid()[:2]+[replace(grid()[2],bbox=(125,100,250,112))]+grid()[3:],grid()[:3]+[replace(grid()[3],bbox=(55,120,90,132))]+grid()[4:]):
            self.assertEqual(detect_page_objects(page(blocks)).candidates[0].kind,'text_group')

    def test_one_row_not_grid(self):
        r=detect_page_objects(page(grid()[:3]+[block(9,(300,100,350,112))]))
        self.assertEqual(r.candidates[0].kind,'text_group')

    def test_alignment_tolerance_boundary(self):
        for shift,expected in ((3,'aligned_text_grid'),(3.01,'text_group')):
            blocks=grid(); b=blocks[3]
            blocks[3]=replace(b,bbox=(b.bbox[0]+shift,b.bbox[1],b.bbox[2]+shift,b.bbox[3]))
            self.assertEqual(detect_page_objects(page(blocks)).candidates[0].kind,expected)

    def test_common_row_intersection_not_transitive(self):
        blocks=[block(0,(40,100,80,110)),block(1,(120,108,160,118)),block(2,(200,116,240,126)),
                block(3,(40,140,80,150)),block(4,(120,140,160,150)),block(5,(200,140,240,150))]
        self.assertTrue(all(c.kind=='text_group' for c in detect_page_objects(page(blocks)).candidates))

    def test_duplicate_geometry_identity_not_deduplicated(self):
        p=page([block(0,(40,100,80,110),'raster_image'),block(1,(40,100,80,110),'raster_image')])
        r=detect_page_objects(p)
        self.assertEqual([c.block_ordinals for c in r.candidates],[(0,),(1,)])

    def test_wide_table_split_by_layout_retains_uncertainty(self):
        # Same geometry as two-column text, not a reliable semantic table decision.
        p=page([replace(b,text=str(b.ordinal)) for b in columns()])
        r=detect_page_objects(p)
        self.assertIsNotNone(r.segmentation.layout.gutter)
        self.assertIn('TABLE_COLUMN_AMBIGUITY',r.warnings)
        self.assertEqual(Counter(i for c in r.candidates for i in c.block_ordinals),Counter(range(8)))
