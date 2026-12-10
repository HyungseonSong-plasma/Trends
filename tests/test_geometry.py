"""Coordinate contract tests, with PyMuPDF only as a migration reference."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

from reader.geometry import area, checked_bbox, intersection, render_clip, rotate_bbox
from reader.pdf_reader import PDFReader


class GeometryTests(unittest.TestCase):
    def test_rotations(self):
        expected = {
            0: (10, 20, 70, 100), 90: (200, 10, 280, 70),
            180: (130, 200, 190, 280), 270: (20, 130, 100, 190),
        }
        for rotation, box in expected.items():
            with self.subTest(rotation=rotation):
                self.assertEqual(rotate_bbox((10, 20, 70, 100), 200, 300, rotation), box)

    def test_intersection(self):
        self.assertEqual(intersection((-1, 0, 3, 4), (0, 1, 4, 5)), (0, 1, 3, 4))
        self.assertIsNone(intersection((0, 0, 1, 1), (1, 0, 2, 1)))
        self.assertEqual(area((0, 1, 3, 4)), 9)

    def test_invalid_boxes(self):
        for box in [(1, 0, 0, 1), (0, 0, 0, 1), (0, 0, float('nan'), 1), (0, 0, 1, float('inf')), (1, 2, 3)]:
            with self.subTest(box=box), self.assertRaises(ValueError):
                checked_bbox(box)
        with self.assertRaises(ValueError):
            rotate_bbox((0, 0, 1, 1), 10, 10, 45)

    def test_clip_and_limit(self):
        self.assertEqual(render_clip((-5, -5, 20, 30), (0, 0, 200, 300), 0, 72), (0, 0, 20, 30))
        self.assertEqual(render_clip(None, (0, 0, 200, 300), 90, 72), (0, 0, 200, 300))
        with self.assertRaises(ValueError):
            render_clip((300, 300, 400, 400), (0, 0, 200, 300), 0, 72)
        with self.assertRaises(ValueError):
            render_clip(None, (0, 0, 10000, 10000), 0, 72)

    def test_rotated_cropped_render_pixels(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'geometry.pdf'
            with pymupdf.open() as doc:
                for rotation in (0, 90, 180, 270):
                    p = doc.new_page(width=300, height=400)
                    p.insert_text((60, 90), 'geometry')
                    p.draw_rect((60, 70, 100, 110), color=(1, 0, 0), fill=(0, 1, 0))
                    p.set_cropbox(pymupdf.Rect(30, 40, 250, 350))
                    p.set_rotation(rotation)
                doc.save(path)
            reader = PDFReader()
            with pymupdf.open(path) as doc:
                for p in doc:
                    for bbox in (None, (10, 20, 70, 100), (-5, -5, 70, 100), (10.25, 20.5, 70.75, 100.125)):
                        with self.subTest(rotation=p.rotation, bbox=bbox):
                            clip = pymupdf.Rect(bbox) * p.rotation_matrix if bbox is not None else p.rect
                            clip &= p.rect
                            expected = p.get_pixmap(dpi=144, clip=clip, alpha=False).tobytes('png')
                            self.assertEqual(reader.render(path, p.number + 1, dpi=144, bbox=bbox), expected)
