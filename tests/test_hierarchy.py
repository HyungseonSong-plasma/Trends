import unittest
from dataclasses import replace
from core.contracts import Page, PageGeometry, RawBlock
from document.contracts import ObjectType as O
from document.semantic import classify_page
from document.hierarchy import reconstruct_document


def page(n, *blocks):
    return Page(n, '', PageGeometry(0,(0,0,200,200),(0,0,200,200),(0,0,200,200)),blocks)


def text(i, y, value, x=10, w=100):
    return RawBlock(i,'text',(x,y,x+w,y+10),value)


def build(*pages):
    return reconstruct_document((p,classify_page(p)) for p in pages)


def nodes(result):
    return {n.id:n for n in result.nodes}


class HierarchyTests(unittest.TestCase):
    def test_number_prefix_and_cross_page(self):
        r=build(page(1,text(0,10,'1. Introduction'),text(1,30,'1.1 Details'),text(2,50,'x = y (1)')),
                page(2,text(0,10,'continued'),text(1,30,'2. Results'),text(2,50,'2.1 Notes')))
        d=nodes(r)
        self.assertEqual([d[k].parent for k in ('p1:b0','p1:b1','p1:b2','p2:b0','p2:b1','p2:b2')],
                         [None,'p1:b0','p1:b1','p1:b1',None,'p2:b1'])
        self.assertEqual(r.order_status,'PROVISIONAL')

    def test_missing_ancestor_and_style_reset(self):
        r=build(page(1,text(0,10,'1. Introduction'),text(1,30,'1.2.3 Missing'),text(2,50,'II. Results')))
        self.assertTrue(all(n.parent is None for n in r.nodes))

    def test_caption_tree_and_unknown_region(self):
        p=page(1,text(0,5,'I. Results'),RawBlock(1,'raster_image',(20,20,100,60)),
               text(2,62,'Fig. 1. Plot',20,80),RawBlock(3,'raster_image',(20,100,100,140)))
        r=build(p); d=nodes(r)
        self.assertEqual(d['p1:r0'].parent,'p1:b0')
        self.assertEqual(d['p1:b1'].parent,'p1:r0')
        self.assertEqual(d['p1:b2'].parent,'p1:r0')
        self.assertIsNone(d['p1:r1'].parent)
        self.assertEqual(r.pages[0],classify_page(p))

    def test_conflicting_ownership(self):
        p=page(1,RawBlock(0,'raster_image',(20,20,100,60)),text(1,62,'Fig. 1. Plot',20,80))
        s=classify_page(p)
        r=reconstruct_document([(p,replace(s,regions=s.regions*2))])
        self.assertTrue(all(n.parent is None for n in r.nodes))

    def test_outside_root(self):
        r=build(page(1,text(0,10,'I. Results'),text(1,30,'outside',-130)))
        self.assertEqual(nodes(r)['p1:b1'].reason,'unplaced_source')
        self.assertIsNone(nodes(r)['p1:b1'].parent)

    def test_equation_fragments_not_merged(self):
        r=build(page(1,text(0,20,'x = y',10,30),text(1,20,'(1)',70,20)))
        self.assertEqual([(c.blocks,c.kind) for c in r.continuations],[((0,1),O.EQUATION)])
        self.assertEqual(len(r.nodes),2)

    def test_text_continuation(self):
        p=page(1,text(0,10,'The experiment measures several different quantities across the operating conditions. The final result is'),text(1,24,'consistent with the model'))
        self.assertEqual(build(p).continuations[0].kind,O.PARAGRAPH)
        self.assertFalse(build(page(1,*p.blocks[:1],text(1,30,'consistent with the model'))).continuations)

    def test_caption_continuation(self):
        r=build(page(1,text(0,10,'Fig. 1. Values measured at'),text(1,23,'different pressures')))
        self.assertEqual(r.continuations[0].kind,O.CAPTION)

    def test_invalid_input(self):
        p=page(1,text(0,10,'abc'))
        with self.assertRaises(ValueError): build(page(2))
        with self.assertRaises(ValueError): reconstruct_document([(p,classify_page(page(1)))])

    def test_empty(self):
        self.assertEqual(build().nodes,())
        self.assertEqual(build(page(1)).nodes,())

    def test_region_serialization_at_caption(self):
        p=page(1,RawBlock(0,'raster_image',(20,20,100,60)),text(1,62,'Fig. 1. Plot',20,80),text(2,90,'other'))
        d=nodes(build(p))
        self.assertLess(d['p1:r0'].ordinal,d['p1:b2'].ordinal)

    def test_partial_geometry_root(self):
        p=page(1,text(0,10,'I. Results'),text(1,30,'partly outside',-10))
        d=nodes(build(p))
        self.assertIsNone(d['p1:b1'].parent)
        self.assertEqual(d['p1:b1'].reason,'unplaced_source')

    def test_linked_caption_continuation(self):
        p=page(1,RawBlock(0,'raster_image',(20,20,100,60)),text(1,62,'Fig. 1. Results at',20,80),text(2,75,'different pressures',20,80))
        r=build(p)
        self.assertEqual(nodes(r)['p1:b1'].parent,'p1:r0')
        self.assertIsNone(nodes(r)['p1:b2'].parent)
        self.assertEqual(r.continuations[0].blocks,(1,2))

    def test_broken_region_reference(self):
        p=page(1,RawBlock(0,'raster_image',(20,20,100,60)),text(1,62,'Fig. 1. Plot',20,80))
        s=classify_page(p)
        with self.assertRaises(ValueError):
            reconstruct_document([(p,replace(s,regions=(replace(s.regions[0],raw_ordinals=(99,)),)))])
