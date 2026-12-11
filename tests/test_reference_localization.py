import copy
import unittest
from verification.reference_localization import FOLDER, ROOT, load, validate, match, summarize

def obj(id,box):return {'object_id':id,'bbox':box}

class ReferenceLocalizationTests(unittest.TestCase):
    def setUp(self):
        self.plan=load(FOLDER/'annotation_plan.json');self.draft=load(FOLDER/'reference_draft.json')
        self.manifest=load(ROOT/'rev04c'/'corpus_subset.json')
    def test_frozen_reference_contract(self):
        validate(self.plan,self.draft,self.manifest)
        self.assertEqual(sum(len(p['objects']) for p in self.draft['pages']),14)
    def test_changed_page_scope(self):
        self.draft['pages'][0]['page']+=1
        with self.assertRaises(ValueError):validate(self.plan,self.draft,self.manifest)
    def test_duplicate_reference(self):
        p=self.draft['pages'][0];p['objects'].append(copy.deepcopy(p['objects'][0]))
        with self.assertRaises(ValueError):validate(self.plan,self.draft,self.manifest)
    def test_invalid_bbox(self):
        self.draft['pages'][0]['objects'][0]['bbox']=[0,0,1001,1]
        with self.assertRaises(ValueError):validate(self.plan,self.draft,self.manifest)
    def test_duplicate_candidate_identity(self):
        c=obj('c',[0,0,10,10])
        with self.assertRaises(ValueError):match([], [c,c])
    def test_duplicate_hypotheses_count_as_fp(self):
        r=match([obj('r',[0,0,10,10])],[obj('a',[0,0,10,10]),obj('b',[0,0,10,10])])
        self.assertEqual((r['tp'],r['fp'],r['fn']),(1,1,0))
    def test_maximum_cardinality_not_greedy(self):
        refs=[obj('a',[0,0,10,10]),obj('b',[3,0,13,10])]
        candidates=[obj('x',[0,0,10,10]),obj('y',[0,0,6,10])]
        self.assertEqual(match(refs,candidates)['tp'],2)
    def test_no_reference_or_no_candidate(self):
        a=obj('a',[0,0,10,10])
        self.assertEqual(match([], [a])['fp'],1)
        self.assertEqual(match([a], [])['fn'],1)
        self.assertEqual(summarize({'tp':0,'fp':0,'fn':0}),{'tp':0,'fp':0,'fn':0,'precision':None,'recall':None})
    def test_iou_boundary(self):
        self.assertEqual(match([obj('a',[0,0,10,10])],[obj('b',[0,0,5,10])])['tp'],1)
        self.assertEqual(match([obj('a',[0,0,10,10])],[obj('b',[0,0,4,10])])['tp'],0)
