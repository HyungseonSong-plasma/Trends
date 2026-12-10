import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from verification.expanded_corpus import baseline, validate_inputs, check_partition
from core.contracts import Page, PageGeometry, RawBlock, ReaderInfo
from document.objects import detect_page_objects, PageObjectCandidates


class ExpandedCorpusTests(unittest.TestCase):
    def setUp(self):
        self.manifest = {'roles_frozen': True, 'papers': [
            ['P001', 'never.pdf', 'source', 'holdout', 1, 1, 'hash1'],
            ['P002', 'dev.pdf', 'source', 'development', 2, 1, 'hash2']]}

    def test_holdout_not_read(self):
        class Reader:
            info = ReaderInfo('test', '1', 'test', '1')
            def pages(self, path):
                raise AssertionError('Unexpected PDF read')
        with TemporaryDirectory() as root:
            result = baseline(Path(root), {**self.manifest, 'papers': self.manifest['papers'][:1]},
                              {'pages': []}, [Reader()])
        self.assertEqual(result['readers'][0]['papers'], [])
        self.assertEqual(result['holdout_inference_pages'], 0)

    def test_reject_holdout_labels(self):
        with self.assertRaisesRegex(ValueError, 'outside development'):
            validate_inputs(self.manifest, {'pages': [['P001', 1, 1, [], []]]})

    def test_reject_duplicate_hash(self):
        self.manifest['papers'][1][-1] = 'hash1'
        with self.assertRaisesRegex(ValueError, 'Duplicate paper'):
            validate_inputs(self.manifest, {'pages': []})

    def test_conservation_failure(self):
        g = PageGeometry(0, (0, 0, 100, 100), (0, 0, 100, 100), (0, 0, 100, 100))
        page = Page(1, '', g, (RawBlock(0, 'text', (10, 10, 20, 20), 'x'),))
        result = detect_page_objects(page)
        check_partition(page, result)
        with self.assertRaisesRegex(ValueError, 'conservation'):
            check_partition(page, PageObjectCandidates(result.segmentation, (), ()))
