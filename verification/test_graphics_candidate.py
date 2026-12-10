"""Independent authored geometry fixtures, not engine-to-engine equality tests."""
import unittest
from contextlib import closing
from io import BytesIO
from itertools import product

import pypdfium2 as pdfium
from PIL import Image, ImageChops
from pypdf import PdfReader, PdfWriter
from pypdf.generic import FloatObject, NameObject, RectangleObject
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .graphics_candidate import extract_graphics


def fixture(media, crop, unit, rotation):
    src = BytesIO()
    c = canvas.Canvas(src, pagesize=(300, 400))
    c.beginForm('inner', 0, 0, 100, 100)
    c.setFillColorRGB(1, 0, 0)
    c.rect(10, 20, 20, 30, stroke=0, fill=1)
    c.drawImage(ImageReader(Image.new('RGB', (7, 5), (0, 0, 255))), 40, 20, 10, 15)
    c.endForm()
    c.beginForm('outer', 0, 0, 200, 200)
    c.translate(20, 30)
    c.scale(2, 1)
    c.doForm('inner')
    c.endForm()
    c.saveState()
    c.translate(130, 80)
    c.rotate(90)
    c.doForm('outer')
    c.restoreState()
    c.showPage()
    c.save()
    w = PdfWriter()
    page = w.add_page(PdfReader(BytesIO(src.getvalue())).pages[0])
    page.mediabox = RectangleObject(media)
    page.cropbox = RectangleObject(crop)
    page.rotate(rotation)
    page[NameObject('/UserUnit')] = FloatObject(unit)
    out = BytesIO()
    w.write(out)
    return out.getvalue()


class GraphicsTests(unittest.TestCase):
    def test_nested_geometry(self):
        layouts = [((0,0,300,400),(30,50,250,360),(30,50,250,360)),
                   ((-50,-70,250,330),(-20,-20,200,290),(-20,-20,200,290)),
                   ((0,0,300,400),(-20,-20,350,450),(0,0,300,400))]
        for (media,crop,visible), unit, rotation in product(layouts,(0.5,1,2),(0,90,180,270)):
            with self.subTest(unit=unit, rotation=rotation, crop=crop):
                with pdfium.PdfDocument(fixture(media,crop,unit,rotation)) as d, closing(d[0]) as p:
                    result=extract_graphics(p,unit)
                path, = [g for g in result if g.kind=='vector_path']
                image, = [g for g in result if g.kind=='raster_image']
                self.assertEqual((path.depth,image.depth),(2,2))
                self.assertEqual(image.pixel_size,(7,5))
                self.assertFalse(path.stroke)
                self.assertTrue(path.points[-1].closes)
                # inner point (x,y) -> (130-(y+30), 80+(2*x+20))
                def expected(x,y):
                    return ((100-y-visible[0])*unit, (visible[3]-100-2*x)*unit)
                for actual, want in zip(path.points[0].point,expected(10,20)):
                    self.assertAlmostEqual(actual,want,places=3)
                for actual,want in zip(path.bbox,(expected(10,50)[0], expected(30,50)[1], expected(10,20)[0], expected(10,20)[1])):
                    self.assertAlmostEqual(actual,want,places=3)
                for actual,want in zip(image.bbox,(expected(40,35)[0],expected(50,35)[1],expected(40,20)[0],expected(40,20)[1])):
                    self.assertAlmostEqual(actual,want,places=3)
                # Normalized image-local top-left, top-right, bottom-left.
                a,b,c,d,e,f = image.image_transform
                for (u,v), (x,y) in [((0,0),(40,35)), ((1,0),(50,35)), ((0,1),(40,20))]:
                    for actual,want in zip((a*u+c*v+e,b*u+d*v+f), expected(x,y)):
                        self.assertAlmostEqual(actual,want,places=3)
                self.assertFalse(any(g.issues for g in result))

    def test_depth_limit_and_invalid_unit(self):
        with pdfium.PdfDocument(fixture((0,0,300,400),(0,0,300,400),1,0)) as d, closing(d[0]) as p:
            self.assertEqual(len(extract_graphics(p,1,max_depth=1)),1)
            self.assertIn('FORM_DEPTH_LIMIT',extract_graphics(p,1,max_depth=1)[0].issues)
            for unit in (0,-1,float('nan')):
                with self.assertRaises(ValueError): extract_graphics(p,unit)

    def test_rendered_pixels(self):
        with pdfium.PdfDocument(fixture((0,0,300,400),(0,0,300,400),2,0)) as d, closing(d[0]) as p:
            result=extract_graphics(p,2)
            with closing(p.render(scale=2)) as bmp:
                img=bmp.to_pil().convert('RGB')
            for kind,color in [('vector_path',(255,0,0)),('raster_image',(0,0,255))]:
                graphic,=[g for g in result if g.kind==kind]
                r,g,b=ImageChops.difference(img,Image.new('RGB',img.size,color)).split()
                mask=ImageChops.lighter(ImageChops.lighter(r,g),b).point(lambda v: 255 if v==0 else 0)
                for a,b in zip(mask.getbbox(),graphic.bbox): self.assertLessEqual(abs(a-b),1)

    def test_empty_page(self):
        w=PdfWriter(); w.add_blank_page(100,100); out=BytesIO(); w.write(out)
        with pdfium.PdfDocument(out.getvalue()) as d, closing(d[0]) as p:
            self.assertEqual(extract_graphics(p,1),())

if __name__=='__main__': unittest.main()
