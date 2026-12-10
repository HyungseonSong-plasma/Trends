"""Independent physical-coordinate oracle: a known filled rectangle, not engine rotation matrices."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

from reader.pdf_reader import PDFReader
from reader.geometry import render_clip


class CoordinateCompatibilityTests(unittest.TestCase):
    def test_physical_rotation_and_clip(self):
        # Effective visible area = 440 x 620 points (220 x 310 canvas units, UserUnit=2).
        # Rectangle at (60, 460, 140, 520), independently derived from native PDF geometry.
        bbox = (60, 460, 140, 520)
        for rotation, dimensions, expected in (
            (0, (440, 620), (60, 460, 140, 520)),
            (90, (620, 440), (100, 60, 160, 140)),
            (180, (440, 620), (300, 100, 380, 160)),
            (270, (620, 440), (460, 300, 520, 380)),
        ):
            with self.subTest(rotation=rotation):
                self.assertEqual(render_clip(bbox, (0, 0, *dimensions), rotation, 72), expected)

    def test_render_known_marker(self):
        # Media and crop coordinates are native PDF units; the marker has no stroke.
        # Test 3 layouts x 2 units x 4 rotations, with an independent physical oracle.
        layouts = (
            ((0, 0, 300, 400), (30, 50, 250, 360), (30, 50, 250, 360)),
            ((-50, -70, 250, 330), (-20, -20, 200, 290), (-20, -20, 200, 290)),
            ((0, 0, 300, 400), (-20, -20, 350, 450), (0, 0, 300, 400)),
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'marker.pdf'
            expected = []
            with pymupdf.open() as doc:
                for media, crop, visible in layouts:
                    for unit in (1, 2):
                        for rotation in (0, 90, 180, 270):
                            page = doc.new_page(width=300, height=400)
                            # Content stream uses native PDF coordinates, independent of MuPDF transforms.
                            page.draw_rect((10, 10, 20, 20))
                            doc.update_stream(page.get_contents()[0], b'1 0 0 rg 60 100 40 30 re f')
                            for key, box in (('MediaBox', media), ('CropBox', crop)):
                                doc.xref_set_key(page.xref, key, '[' + ' '.join(map(str, box)) + ']')
                            doc.xref_set_key(page.xref, 'UserUnit', str(unit))
                            doc.xref_set_key(page.xref, 'Rotate', str(rotation))
                            left, bottom, right, top = visible
                            bbox = tuple(unit * v for v in (60-left, top-130, 100-left, top-100))
                            dims = (40*unit, 30*unit) if rotation in (0, 180) else (30*unit, 40*unit)
                            expected.append((bbox, dims))
                doc.save(path)
            for index, (bbox, dims) in enumerate(expected, 1):
                with self.subTest(page=index):
                    result = pymupdf.Pixmap(PDFReader().render(path, index, dpi=72, bbox=bbox))
                    self.assertEqual((result.width, result.height), dims)
                    self.assertEqual(result.samples, bytes((255, 0, 0)) * (dims[0] * dims[1]))
