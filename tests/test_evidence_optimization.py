"""Call-count and fail-closed checks for every public extractor."""
import json
import unittest
from dataclasses import replace
from unittest.mock import patch
from document.evidence import Evidence, canonical, digest, verify_page
from document.equations import extract_equations
from document.tables import extract_tables
from document.figures import extract_figures
from document.scientific_objects import extract_scientific_objects
from test_scientific_objects import mixed_fixture
from test_tables import fixture as table_fixture

PUBLIC = (extract_scientific_objects, extract_equations, extract_tables, extract_figures)

class EvidenceOptimizationTests(unittest.TestCase):
    def test_exact_verification_counts(self):
        args=mixed_fixture()
        original=Evidence.verify
        for extract in PUBLIC:
            with self.subTest(extractor=extract.__name__):
                with patch.object(Evidence,'verify',autospec=True,side_effect=original) as full, patch('document.evidence.verify_page',wraps=verify_page) as page:
                    extract(*args)
                self.assertEqual(full.call_count,1)
                self.assertEqual(page.call_count,len(args[1]))
                self.assertEqual([c.args[1].number for c in page.call_args_list],[1,2,3])
    def test_default_verify_return_unchanged(self):
        doc,raw,conf,e=mixed_fixture()
        self.assertIsNone(e.verify(doc,raw,conf))
    def test_snapshot_recursively_readonly(self):
        doc,raw,conf,e=mixed_fixture()
        s=e.verify(doc,raw,conf,_snapshot=True)
        with self.assertRaises(TypeError): s.manifest['schema_version']='bad'
        with self.assertRaises(TypeError): s.pages[0]['semantic']['blocks'][0]['kind']='bad'
        with self.assertRaises(TypeError): s.pages[0]['detail']['blocks'][0]['lines'][0]['spans'][0]['chars'][0]['bbox'][0]=99
    def test_every_public_path_rejects_rehashed_reference(self):
        doc,raw,conf,e=table_fixture()
        r=json.loads(e.pages[0]);m=json.loads(e.manifest)
        old=r['fragments'][0]['source'];bad=[999,0,0];r['fragments'][0]['source']=bad
        for region in r['semantic']['regions']:
            if region['grid']:
                region['grid']['rows']=[[bad if x==old else x for x in row] for row in region['grid']['rows']]
        record=canonical(r);m['page_sha256']=[digest(record)]
        for extract in PUBLIC:
            with self.subTest(extractor=extract.__name__),self.assertRaisesRegex(ValueError,'fragment reference'):
                extract(doc,raw,conf,Evidence(canonical(m),(record,)))
    def test_no_cached_success_after_raw_change(self):
        doc,raw,conf,e=mixed_fixture()
        for extract in PUBLIC:
            with self.subTest(extractor=extract.__name__):
                extract(doc,raw,conf,e)
                with self.assertRaisesRegex(ValueError,'raw snapshot mismatch'):
                    extract(doc,(replace(raw[0],text='changed'),*raw[1:]),conf,e)
    def test_late_invalid_page_blocks_all_extraction(self):
        doc,raw,conf,e=mixed_fixture()
        with patch('document.scientific_objects._extract_equations') as eq, patch('document.scientific_objects._extract_tables') as tab, patch('document.scientific_objects._extract_figures') as fig:
            with self.assertRaisesRegex(ValueError,'raw snapshot mismatch'):
                extract_scientific_objects(doc,(*raw[:-1],replace(raw[-1],text='changed')),conf,e)
        for f in (eq,tab,fig): f.assert_not_called()
