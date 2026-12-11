import unittest
from dataclasses import replace
from unittest.mock import patch
from document.evidence import Evidence
from document.region_evidence import inspect_region_evidence,_geometry,_area
from verification.equation_design_fixture import fixture,PLAN,load
from verification.region_evidence_probe import best,hit

class RegionEvidenceTests(unittest.TestCase):
    def args(self):
        p=load(PLAN)
        return fixture(next(c for c in p['cases'] if c['id']=='EQ018'),p['frame'])
    def test_exact_raw_and_physical_layers(self):
        d,p,c,e=self.args();v,=inspect_region_evidence(d,p,c,e)
        self.assertEqual({o.index for o in v.observations if o.layer=='RAW_BLOCK'},{b.ordinal for b in p[0].blocks})
        self.assertTrue(all(o.kind=='unknown' for o in v.observations if o.layer=='PHYSICAL_CANDIDATE'))
        self.assertEqual(v.raw_run_id,d.raw_run_id)
    def test_one_verification(self):
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            inspect_region_evidence(*self.args())
            self.assertEqual(m.call_count,1)
    def test_tampered_evidence(self):
        d,p,c,e=self.args()
        with self.assertRaises(ValueError):inspect_region_evidence(d,p,c,replace(e,pages=(e.pages[0]+' ',)))
    def test_geometry_invalid_not_inferred(self):
        self.assertEqual(_geometry((0,0,0,10)),((0,0,0,10),'UNRESOLVED'))
        self.assertEqual(_geometry((0,0,float('nan'),10)),(None,'UNRESOLVED'))
        self.assertEqual(_area((0,0,10,10),(10,0,20,10)),0)
    def test_coverage_not_classification(self):
        o={'layer':'SEMANTIC_REGION','index':0,'kind':'unknown','geometry_kind':'text_grid','bbox':[0,0,10,10]}
        self.assertTrue(hit(best([0,0,10,10],[o])))
        self.assertFalse(hit(best([0,0,10,10],[])))
        self.assertFalse(hit(best([0,0,100,100],[o])))
    def test_repeat_immutable(self):
        a=self.args();self.assertEqual(inspect_region_evidence(*a),inspect_region_evidence(*a))
