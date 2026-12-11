import copy
import unittest
from pathlib import Path
from conformance import load
from meta_verification import run, PLAN

ROOT=Path(__file__).resolve().parents[2]

class MetaVerificationTests(unittest.TestCase):
    def test_frozen_case_matrix(self):
        plan=load(ROOT/PLAN)
        report=run(ROOT,plan)
        self.assertEqual(len(report['rows']),31)
        self.assertEqual(report['counts'],{'MATCH':31,'FALSE_NEGATIVE':0,'FALSE_POSITIVE':0,'ERROR':0,'MISMATCH':0},report['rows'])
        self.assertEqual(report['gate_status'],'NOT_EVALUATED')
    def test_unfrozen_plan_rejected(self):
        plan=load(ROOT/PLAN)
        altered=copy.deepcopy(plan)
        altered['cases'][0]['expected']='REJECT'
        with self.assertRaises(ValueError): run(ROOT,altered)
    def test_repeated_frozen_matrix(self):
        plan=load(ROOT/PLAN)
        self.assertEqual(run(ROOT,plan),run(ROOT,plan))
