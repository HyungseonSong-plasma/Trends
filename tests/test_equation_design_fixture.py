import copy
import unittest
from verification.equation_design_fixture import PLAN,load,validate,compare,fixture

class EquationDesignFixtureTests(unittest.TestCase):
    def setUp(self):self.plan=load(PLAN)
    def test_frozen_plan(self):self.assertEqual(validate(self.plan),20)
    def test_duplicate_case(self):
        self.plan['cases'].append(copy.deepcopy(self.plan['cases'][0]))
        with self.assertRaises(ValueError):validate(self.plan)
    def test_missing_reference(self):
        self.plan['cases'][0]['expected'][0]['lines']=[[9,0]]
        with self.assertRaises(ValueError):validate(self.plan)
    def test_duplicate_reference(self):
        self.plan['cases'][0]['expected'][0]['lines']=[[0,0],[0,0]]
        with self.assertRaises(ValueError):validate(self.plan)
    def test_invalid_geometry(self):
        self.plan['cases'][0]['blocks'][0][0]['bbox']=[20,30,20,40]
        with self.assertRaises(ValueError):validate(self.plan)
    def test_exact_membership(self):
        c=self.plan['cases'][0]
        o={'label':'1','lines':[[0,0]],'status':'PROVISIONAL','exact_glyph_coverage':True}
        self.assertEqual(compare(c,[o]),'MATCH')
        self.assertEqual(compare(c,[o,o]),'MEMBERSHIP_LABEL_OR_STATUS_MISMATCH')
        self.assertEqual(compare(c,[]),'FALSE_NEGATIVE')
        self.assertEqual(compare(c,[{**o,'exact_glyph_coverage':False}]),'MEMBERSHIP_LABEL_OR_STATUS_MISMATCH')
    def test_negative_no_extra(self):
        c=next(x for x in self.plan['cases'] if x['id']=='EQ012')
        self.assertEqual(compare(c,[]),'MATCH')
        self.assertEqual(compare(c,[{'label':'12','lines':[[0,0]]}]),'FALSE_POSITIVE')
    def test_ambiguity_no_unique_claim(self):
        c=self.plan['cases'][-1]
        self.assertEqual(compare(c,[]),'MATCH')
        self.assertEqual(compare(c,[{'label':'20a','lines':[[0,0],[1,0]],'status':'PROVISIONAL'}]),'UNSAFE_UNIQUE_CLAIM')
        self.assertEqual(compare(c,[{'label':'20a','lines':[[0,0],[1,0]],'status':'AMBIGUOUS'}]),'MATCH')
    def test_fixture_actual_verification(self):
        doc,raw,conf,e=fixture(self.plan['cases'][0],self.plan['frame'])
        self.assertIsNone(e.verify(doc,raw,conf))
