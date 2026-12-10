import unittest
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from verification.corpus_pilot import intersection, iou, evaluate, run
from core.contracts import Page, PageGeometry, RawBlock


class CorpusPilotTests(unittest.TestCase):
    def test_iou(self):
        self.assertEqual(iou((0, 0, 2, 2), (0, 0, 2, 2)), 1)
        self.assertAlmostEqual(iou((0, 0, 2, 2), (1, 0, 3, 2)), 1/3)
        self.assertEqual(intersection((0, 0, 1, 1), (1, 0, 2, 1)), 0)
        self.assertEqual(iou((0, 0, 0, 0), (0, 0, 0, 0)), 0)

    def test_no_grid_preserves_miss(self):
        g = PageGeometry(0, (0, 0, 100, 100), (0, 0, 100, 100), (0, 0, 100, 100))
        page = Page(1, '', g, (RawBlock(0, 'text', (10, 10, 30, 30), 'a\nb'),))
        result = evaluate(page, [{'id': 'T', 'bbox': [9, 9, 31, 31]}])
        self.assertEqual(result['grid_count'], 0)
        self.assertEqual(result['tables'][0]['best_grid_iou'], 0)
        self.assertEqual(result['tables'][0]['multiline_text_blocks'], 1)

    def test_grid_match(self):
        g = PageGeometry(0, (0, 0, 100, 100), (0, 0, 100, 100), (0, 0, 100, 100))
        blocks = tuple(RawBlock(i*2+j, 'text', (10+j*20, 10+i*4, 20+j*20, 13+i*4), 'x')
                       for i in range(2) for j in range(2))
        page = Page(1, '', g, blocks)
        result = evaluate(page, [{'id': 'T', 'bbox': [10, 10, 40, 17]}])
        self.assertEqual(result['grid_count'], 1)
        self.assertEqual(result['tables'][0]['best_grid_iou'], 1)

    def test_invalid_reference(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture.pdf'
            path.write_bytes(b'fixture')
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                run(path, {'sha256': 'wrong'}, None)
            digest = hashlib.sha256(b'fixture').hexdigest()
            with self.assertRaisesRegex(ValueError, 'one table'):
                run(path, {'sha256': digest, 'pages': [{'page': 1, 'tables': []}]}, None)
