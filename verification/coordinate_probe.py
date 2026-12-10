"""Audit only: independent PDF fixtures and physical-coordinate PDFium verification.

Run from the project root: python verification/coordinate_probe.py
Requires pypdf, pypdfium2 and Pillow in the audit environment only.
"""
import json
from contextlib import closing
from io import BytesIO
from importlib.metadata import version
from itertools import product

import pypdfium2
from PIL import Image, ImageChops
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, FloatObject, NameObject, RectangleObject


def fixture(media, crop, unit, rotation):
    writer = PdfWriter()
    writer.pdf_header = '%PDF-1.7'
    page = writer.add_blank_page(300, 400)
    page.mediabox = RectangleObject(media)
    page.cropbox = RectangleObject(crop)
    page.rotate(rotation)
    page[NameObject('/UserUnit')] = FloatObject(unit)
    stream = DecodedStreamObject()
    stream.set_data(b'1 0 0 rg 60 100 40 30 re f')
    page[NameObject('/Contents')] = writer._add_object(stream)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def probe(media, crop, visible, unit, rotation):
    data = fixture(media, crop, unit, rotation)
    raw = PdfReader(BytesIO(data)).pages[0]
    scale = float(raw.user_unit)
    l, b, r, t = visible
    w, h = (r-l)*unit, (t-b)*unit
    x0, y0, x1, y1 = ((60-l)*unit, (t-130)*unit, (100-l)*unit, (t-100)*unit)
    # Independent expected positions in the rendered image for an axis-aligned marker.
    expected_box = {0: (x0, y0, x1, y1), 90: (h-y1, x0, h-y0, x1),
                    180: (w-x1, h-y1, w-x0, h-y0), 270: (y0, w-x1, y1, w-x0)}[rotation]
    expected_size = (w, h) if rotation in (0, 180) else (h, w)
    with pypdfium2.PdfDocument(data) as doc, closing(doc[0]) as page:
        canvas = page.get_size()
        effective = page.get_bbox()
        with closing(page.render(scale=scale)) as bitmap:
            image = bitmap.to_pil().convert('RGB')
            size = image.size
            marker = ImageChops.difference(image, Image.new('RGB', size, 'white')).getbbox()
        # PDFium takes crop margins in unscaled canvas units, after rotation.
        a, c, d, e = expected_box
        margins = (a/unit, (expected_size[1]-e)/unit, (expected_size[0]-d)/unit, c/unit)
        with closing(page.render(scale=scale, crop=margins)) as bitmap:
            cropped = bitmap.to_pil().convert('RGB')
            crop_ok = cropped.size == (d-a, e-c) and cropped.getextrema() == ((255,255),(0,0),(0,0))
    return {'media': media, 'crop': crop, 'unit': unit, 'rotation': rotation,
            'pdfium_canvas_size': canvas, 'expected_size_pt': expected_size,
            'effective_box': effective, 'marker_px': marker, 'expected_marker_px': expected_box,
            'passed': scale == unit and effective == visible and size == expected_size and marker == expected_box and crop_ok,
            'crop_passed': crop_ok}


def main():
    layouts = [((0,0,300,400),(30,50,250,360),(30,50,250,360)),
               ((-50,-70,250,330),(-20,-20,200,290),(-20,-20,200,290)),
               ((0,0,300,400),(-20,-20,350,450),(0,0,300,400))]
    rows = [probe(*layout, unit, rotation) for layout, unit, rotation in product(layouts, (0.5, 1, 2), (0,90,180,270))]
    result = {'versions': {name:version(name) for name in ('pypdf','pypdfium2','Pillow')},
              'cases': len(rows), 'passed': sum(row['passed'] for row in rows), 'rows': rows}
    print(json.dumps(result, indent=2))
    if not all(row['passed'] for row in rows):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
