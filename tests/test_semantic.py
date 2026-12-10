import unittest
from core.contracts import Page, PageGeometry, RawBlock, TextFragment
from document.contracts import ObjectType as O
from document.semantic import classify_page
from document.objects import detect_page_objects


def page(*blocks):
    return Page(1, '', PageGeometry(0, (0,0,200,200), (0,0,200,200), (0,0,200,200)), blocks)


def text(i, box, value):
    return RawBlock(i, 'text', box, value)


def image(i, box):
    return RawBlock(i, 'raster_image', box)


def fragments():
    return tuple(TextFragment((i,j,0),(30+40*j,30+12*i,50+40*j,40+12*i))
                 for i in range(3) for j in range(2))


class SemanticTests(unittest.TestCase):
    def test_raster_table_and_figure(self):
        p = page(image(0,(20,20,100,60)),text(1,(20,62,100,70),'Table 1. Values'),
                 image(2,(20,100,100,140)),text(3,(20,142,100,150),'Fig. 2. Plot'))
        r = classify_page(p)
        self.assertEqual([x.kind for x in r.regions],[O.TABLE,O.FIGURE])
        self.assertEqual(r.regions[0].caption_options,(1,))
        self.assertEqual(r.physical,detect_page_objects(p))
        self.assertEqual([x.kind for x in r.blocks],[O.UNKNOWN,O.CAPTION,O.UNKNOWN,O.CAPTION])

    def test_side_caption(self):
        r = classify_page(page(image(0,(20,20,100,60)),text(1,(103,25,180,35),'Table 1. Values')))
        self.assertEqual(r.regions[0].kind,O.TABLE)

    def test_grid_without_caption_not_table(self):
        r = classify_page(page(),fragments(),detail_sha256='a'*64)
        self.assertTrue(r.regions)
        self.assertTrue(all(x.kind == O.UNKNOWN for x in r.regions))

    def test_grid_with_caption(self):
        r = classify_page(page(text(0,(30,15,90,24),'TABLE I\nVALUES')),fragments(),detail_sha256='a'*64)
        self.assertEqual(r.regions[0].kind,O.TABLE)
        self.assertEqual(r.regions[0].raw_ordinals,())
        self.assertEqual(r.detail_sha256,'a'*64)
        self.assertEqual(r.regions[0].caption_options,(0,))
        self.assertEqual(r,classify_page(page(text(0,(30,15,90,24),'TABLE I\nVALUES')),fragments()[::-1],detail_sha256='a'*64))

    def test_one_caption_two_images(self):
        r = classify_page(page(image(0,(20,20,60,60)),image(1,(65,20,105,60)),text(2,(20,62,105,70),'Fig. 2. Plots')))
        self.assertTrue(all(x.kind == O.UNKNOWN and x.caption_options==(2,) for x in r.regions))

    def test_two_captions_one_image(self):
        r = classify_page(page(image(0,(20,20,100,60)),text(1,(20,62,60,70),'Fig. 1. Plot'),text(2,(60,62,100,70),'Table 2. Values')))
        self.assertEqual(r.regions[0].kind,O.UNKNOWN)
        self.assertEqual(r.regions[0].caption_options,(1,2))

    def test_prose_not_caption(self):
        p = page(text(0,(10,10,180,30),'Table 1 shows the measured values across several different experimental conditions and configurations.'),
                 text(1,(10,40,80,50),'x = y (1)'),text(2,(10,60,120,70),'II. Results'),
                 text(3,(10,80,20,90),'x'),text(4,(-20,10,-10,20),'Fig. 1. Plot'))
        r = classify_page(p)
        self.assertEqual([b.kind for b in r.blocks],[O.PARAGRAPH,O.EQUATION,O.SECTION,O.UNKNOWN,O.UNKNOWN])
        self.assertEqual(len(r.blocks),len(p.blocks))

    def test_grid_cannot_be_figure(self):
        r = classify_page(page(text(0,(30,65,90,72),'Fig. 1. Plot')),fragments(),detail_sha256='a'*64)
        self.assertTrue(all(x.kind == O.UNKNOWN for x in r.regions))

    def test_digest_required(self):
        with self.assertRaises(ValueError):
            classify_page(page(),fragments())
        with self.assertRaises(ValueError):
            classify_page(page(),detail_sha256='broken')

    def test_distant_image(self):
        r = classify_page(page(image(0,(20,20,100,60)),text(1,(20,90,100,100),'Fig. 1. Plot')))
        self.assertEqual(r.regions[0].kind,O.UNKNOWN)

    def test_overlapping_promotions_remain_unknown(self):
        r = classify_page(page(image(0,(10,10,60,60)),image(1,(40,40,100,90)),
                               text(2,(10,62,30,70),'Fig. 1. A'),text(3,(75,92,100,100),'Fig. 2. B')))
        self.assertEqual([x.reason for x in r.regions],['overlapping_promotions','overlapping_promotions'])
        self.assertEqual([x.kind for x in r.regions],[O.UNKNOWN,O.UNKNOWN])

    def test_rotated_visible_frame(self):
        p = Page(1,'',PageGeometry(90,(0,0,200,300),(0,0,200,300),(0,0,300,200)),
                 (image(0,(20,220,100,260)),text(1,(20,262,100,270),'Fig. 1. Plot')))
        self.assertEqual(classify_page(p).regions[0].kind,O.FIGURE)

    def test_invalid_detail_geometry_retained_unknown(self):
        fs = tuple(TextFragment(f.source,(f.bbox[0],f.bbox[1]+200,f.bbox[2],f.bbox[3]+200)) for f in fragments())
        r = classify_page(page(),fs,detail_sha256='a'*64)
        self.assertTrue(r.regions)
        self.assertTrue(all(x.kind==O.UNKNOWN for x in r.regions))

    def test_same_geometry_different_caption_semantics(self):
        fs = fragments()
        for label,expected in [('Table 1. Values',O.TABLE),('Figure 1. Values',O.UNKNOWN),('Table 1 shows these values',O.UNKNOWN)]:
            r = classify_page(page(text(0,(30,15,90,24),label)),fs,detail_sha256='a'*64)
            self.assertEqual(r.regions[0].kind,expected)
