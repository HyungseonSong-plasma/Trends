"""Independent synthetic fixtures; audit dependencies only."""
import unittest
from contextlib import closing
from io import BytesIO
from itertools import product

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter
from pypdf.generic import FloatObject, NameObject, RectangleObject
from reportlab.pdfgen import canvas

from .text_candidate import extract_characters
from .physical_coordinates import physical_bbox, physical_point


def fixture(media, crop, unit, rotation):
    src = BytesIO()
    c = canvas.Canvas(src, pagesize=(300, 400))
    text = c.beginText(60, 100)
    text.setFont('Helvetica', 12)
    text.textOut('O')
    text.setFont('Helvetica', 8)
    text.setRise(5)
    text.textOut('+')
    text.setRise(-3)
    text.textOut('2')
    c.drawText(text)
    c.showPage()
    c.save()
    src.seek(0)
    w = PdfWriter()
    page = w.add_page(PdfReader(src).pages[0])
    page.mediabox = RectangleObject(media)
    page.cropbox = RectangleObject(crop)
    page.rotate(rotation)
    page[NameObject('/UserUnit')] = FloatObject(unit)
    out = BytesIO()
    w.write(out)
    return out.getvalue()


class TextCandidateTests(unittest.TestCase):
    def test_physical_bbox(self):
        self.assertEqual(physical_bbox((60,100,70,110),(30,50,250,360),2), (60,500,80,520))
        self.assertEqual(physical_bbox((60,100,60,100),(30,50,250,360),1), (30,260,30,260))
        for unit in (0, -1, float('nan')):
            with self.assertRaises(ValueError):
                physical_bbox((60,100,70,110),(30,50,250,360),unit)

    def test_point_transform(self):
        self.assertEqual(physical_point((60,110),(30,50,250,360),2), (60,500))
        for point, unit in (((float('nan'),0),1), ((0,0),0), ((1e308,0),2)):
            with self.assertRaises(ValueError):
                physical_point(point,(30,50,250,360),unit)

    def test_known_glyph_origins_and_font_sizes(self):
        layouts = [((0,0,300,400),(30,50,250,360),(30,50,250,360)),
                   ((-50,-70,250,330),(-20,-20,200,290),(-20,-20,200,290)),
                   ((0,0,300,400),(-20,-20,350,450),(0,0,300,400))]
        for (media,crop,visible), unit, rotation in product(layouts,(0.5,1,2),(0,90,180,270)):
            with self.subTest(media=media,crop=crop,unit=unit,rotation=rotation):
                with pdfium.PdfDocument(fixture(media,crop,unit,rotation)) as doc, closing(doc[0]) as page:
                    records = extract_characters(page,unit)
                glyphs = [r for r in records if r.generated is False and r.text and not r.text.isspace()]
                self.assertEqual({r.text for r in glyphs},{'O','+','2'})
                chars = {r.text:r for r in glyphs}
                x,y=chars['O'].origin
                self.assertAlmostEqual(x,(60-visible[0])*unit,places=4)
                self.assertAlmostEqual(y,(visible[3]-100)*unit,places=4)
                self.assertAlmostEqual(chars['+'].origin[1],y-5*unit,places=4)
                self.assertAlmostEqual(chars['2'].origin[1],y+3*unit,places=4)
                self.assertAlmostEqual(chars['O'].font_size,12*unit,places=4)
                self.assertAlmostEqual(chars['+'].font_size,8*unit,places=4)
                self.assertAlmostEqual(chars['2'].font_size,8*unit,places=4)
                self.assertTrue(all(r.bbox is not None and r.mapping_error is False for r in glyphs))
                self.assertTrue(all(r.bbox is None for r in records if r.generated is True))

    def test_empty_page(self):
        w=PdfWriter()
        w.add_blank_page(300,400)
        out=BytesIO()
        w.write(out)
        with pdfium.PdfDocument(out.getvalue()) as doc, closing(doc[0]) as page:
            self.assertEqual(extract_characters(page,1),())


if __name__=='__main__':
    unittest.main()
