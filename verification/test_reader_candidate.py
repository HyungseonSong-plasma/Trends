import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import NameObject, NumberObject

from .reader_candidate import CandidateReader, fragment_text


class IntegratedReaderTests(unittest.TestCase):
    def test_explicit_trust_required(self):
        with self.assertRaises(ValueError):
            CandidateReader(trusted_fixtures=False)

    def test_blank_rotated_userunit_page(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture.pdf'
            writer = PdfWriter()
            page = writer.add_blank_page(width=300, height=400)
            page[NameObject('/UserUnit')] = NumberObject(2)
            page.rotate(90)
            writer.write(path)
            reader = CandidateReader(trusted_fixtures=True)
            self.assertEqual(reader.inspect(path).page_count, 1)
            result = next(reader.pages(path))
            self.assertEqual(result.geometry.rendered_rect, (0,0,800,600))
            self.assertIn('NO_TEXT_LAYER', result.warnings)
            self.assertEqual(result.blocks, ())
            layout = reader.detailed_layout(path, 1)
            self.assertEqual(layout['format'], 'physical-layout-candidate-1')
            self.assertEqual(layout['characters'], [])
            with Image.open(BytesIO(reader.render(path, 1, dpi=72))) as im:
                self.assertEqual(im.size, (800,600))
            with self.assertRaises(ValueError):
                reader.render(path, 2)

    def test_native_whitespace_is_not_fabricated(self):
        records = {i: SimpleNamespace(text=t, generated=g) for i, (t, g) in
                   enumerate((('A', False), (' ', True), ('B', False), ('C', False), ('D', False)))}
        self.assertEqual(fragment_text((0, 2), records), 'A B')
        self.assertEqual(fragment_text((2, 4), records), 'BD')
        self.assertEqual(fragment_text((2, 0), records), 'BA')

    def test_image_transform_roundtrip(self):
        from .test_graphics_candidate import fixture
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture.pdf'
            path.write_bytes(fixture((0,0,300,400),(0,0,300,400),2,90))
            reader = CandidateReader(trusted_fixtures=True)
            page = next(reader.pages(path))
            image, = [block for block in page.blocks if block.kind == 'raster_image']
            self.assertEqual(image.attributes['transform'], [0,-40,30,0,130,440])
            self.assertNotIn('IMAGE_TRANSFORM_UNAVAILABLE', page.warnings)

    def test_invalid_page_limit(self):
        for limit in (0,-1,True,1.5):
            with self.assertRaises(ValueError):
                CandidateReader(trusted_fixtures=True,max_pages=limit)

    def test_page_limit(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture.pdf'
            writer = PdfWriter()
            writer.add_blank_page(width=100, height=100)
            writer.add_blank_page(width=100, height=100)
            writer.write(path)
            with self.assertRaises(ValueError):
                CandidateReader(trusted_fixtures=True,max_pages=1).inspect(path)


if __name__ == '__main__':
    unittest.main()
