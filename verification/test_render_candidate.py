"""Independent marker fixtures and crop, limit and metadata checks."""
import unittest
from contextlib import closing
from io import BytesIO
from itertools import product

import pypdfium2 as pdfium
from PIL import Image, ImageChops

from .coordinate_probe import fixture
from .render_candidate import render_png


class RenderingTests(unittest.TestCase):
    def test_physical_marker(self):
        layouts = [((0,0,300,400),(30,50,250,360),(30,50,250,360)),
                   ((-50,-70,250,330),(-20,-20,200,290),(-20,-20,200,290)),
                   ((0,0,300,400),(-20,-20,350,450),(0,0,300,400))]
        for (media,crop,visible), unit, rotation in product(layouts,(.5,1,2),(0,90,180,270)):
            with self.subTest(unit=unit,rotation=rotation,crop=crop):
                l,b,r,t = visible
                w,h = (r-l)*unit,(t-b)*unit
                x0,y0,x1,y1 = (60-l)*unit,(t-130)*unit,(100-l)*unit,(t-100)*unit
                expected = {0:(x0,y0,x1,y1),90:(h-y1,x0,h-y0,x1),
                            180:(w-x1,h-y1,w-x0,h-y0),270:(y0,w-x1,y1,w-x0)}[rotation]
                size = (w,h) if rotation in (0,180) else (h,w)
                with pdfium.PdfDocument(fixture(media,crop,unit,rotation)) as doc, closing(doc[0]) as page:
                    for dpi in (72,144):
                        s=dpi/72
                        im=Image.open(BytesIO(render_png(page,unit,dpi=dpi)))
                        self.assertEqual(im.size,tuple(int(x*s) for x in size))
                        marker=ImageChops.difference(im,Image.new('RGB',im.size,'white')).getbbox()
                        self.assertEqual(marker,tuple(int(x*s) for x in expected))
                        part=Image.open(BytesIO(render_png(page,unit,dpi=dpi,bbox=(x0,y0,x1,y1))))
                        self.assertEqual(part.getextrema(),((255,255),(0,0),(0,0)))
                        self.assertEqual(part.size,(int((expected[2]-expected[0])*s),int((expected[3]-expected[1])*s)))
                        self.assertAlmostEqual(im.info['dpi'][0],dpi,places=1)

    def test_fractional_and_outside_crop(self):
        with pdfium.PdfDocument(fixture((0,0,300,400),(0,0,300,400),1,0)) as doc, closing(doc[0]) as page:
            full=Image.open(BytesIO(render_png(page,1,dpi=72)))
            for box, pixels in [((20.3,30.7,200.1,200.9),(20,30,201,201)),
                                ((-10,-20,100.1,100.1),(0,0,101,101))]:
                im=Image.open(BytesIO(render_png(page,1,dpi=72,bbox=box)))
                self.assertEqual(im.size,full.crop(pixels).size)
                self.assertIsNone(ImageChops.difference(im,full.crop(pixels)).getbbox())

    def test_invalid_arguments(self):
        with pdfium.PdfDocument(fixture((0,0,300,400),(0,0,300,400),1,0)) as doc, closing(doc[0]) as page:
            for dpi in (0,71,301,144.5,True):
                with self.assertRaises(ValueError): render_png(page,1,dpi=dpi)
            for unit in (0,-1,float('nan'),float('inf')):
                with self.assertRaises(ValueError): render_png(page,unit)
            for box in ((0,0,0,10),(1,1,0,0),(400,400,500,500),(0,0,float('nan'),10)):
                with self.assertRaises(ValueError): render_png(page,1,bbox=box)
            with self.assertRaises(ValueError): render_png(page,100,dpi=300)
            # A small crop of a huge page allocates only that region.
            im=Image.open(BytesIO(render_png(page,100,dpi=72,bbox=(0,0,10,10))))
            self.assertEqual(im.size,(10,10))
            with self.assertRaises(ValueError): render_png(page,1e8,dpi=72,bbox=(0,0,10,10))

if __name__ == '__main__': unittest.main()
