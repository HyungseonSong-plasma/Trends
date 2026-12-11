import copy
import unittest
from verification.reference_expansion import EXPANSION, MANIFEST, FOLDER, load, validate_expansion, grouped

class ReferenceExpansionTests(unittest.TestCase):
    def setUp(self):
        self.plan=load(EXPANSION/'annotation_plan.json')
        self.draft=load(EXPANSION/'reference_draft.json')
        self.manifest=load(MANIFEST)
        self.pilot=load(FOLDER/'reference_draft.json')
    def check(self):validate_expansion(self.plan,self.draft,self.manifest,self.pilot)
    def test_frozen_expansion(self):
        self.check()
        self.assertEqual(len(self.draft['pages']),14)
        self.assertEqual(sum(len(p['objects']) for p in self.draft['pages']),41)
    def test_duplicate_page(self):
        self.draft['pages'][-1]=self.draft['pages'][0]
        with self.assertRaises(ValueError):self.check()
    def test_stale_source_hash(self):
        self.draft['pages'][0]['sha256']='0'*64
        with self.assertRaises(ValueError):self.check()
    def test_missing_page(self):
        self.plan['pages'].pop()
        with self.assertRaises(ValueError):self.check()
    def test_duplicate_identity(self):
        p=self.draft['pages'][0];p['objects'].append(copy.deepcopy(p['objects'][0]))
        with self.assertRaises(ValueError):self.check()
    def test_unknown_coverage_cannot_contain_object(self):
        p=self.draft['pages'][0];p['coverage'][p['objects'][0]['kind']]='NOT_EVALUATED'
        with self.assertRaises(ValueError):self.check()
    def test_noninteger_box(self):
        self.draft['pages'][0]['objects'][0]['bbox'][0]=1.5
        with self.assertRaises(ValueError):self.check()
    def test_partial_scope_excluded(self):
        r=grouped([{'kind':'figure','evaluation':'NOT_EVALUATED','tp':1,'fp':5,'fn':7},
                   {'kind':'figure','evaluation':'DRAFT_DIAGNOSTIC','tp':1,'fp':0,'fn':1}])
        self.assertEqual(r['figure']['recall'],0.5)
        self.assertEqual(r['figure']['complete_page_scopes'],1)
        self.assertIsNone(r['equation']['recall'])
