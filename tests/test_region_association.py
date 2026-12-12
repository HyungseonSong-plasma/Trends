import unittest
from dataclasses import replace
from unittest.mock import patch
from types import SimpleNamespace
from document.region_evidence import RegionObservation
from document.region_association import associate,inspect_region_associations
from document.evidence import Evidence
from verification.equation_design_fixture import fixture,PLAN,load
from verification.region_association_probe import FOLDER

def grid(i,kind,rows,cols,caption=(),offset=0,bbox=(10,10,100,100)):
    return RegionObservation('SEMANTIC_REGION',i,kind,'text_grid',bbox,'VALID','synthetic',(),
        tuple(tuple((r,c+offset,0) for c in range(cols)) for r in range(rows)),caption)
def case(kind):
    a=grid(0,'table',6,2,(7,));b=grid(1,'unknown',6,4,bbox=(5,5,130,100))
    if kind=='larger_disjoint_refs':b=grid(1,'unknown',6,4,offset=10)
    if kind=='competing_qualifiers':return [a,b,replace(b,index=2)]
    if kind=='no_caption_anchor':a=replace(a,caption_options=())
    if kind=='candidate_has_caption':b=replace(b,caption_options=(8,))
    if kind=='other_typed_region_overlap':return [a,b,replace(a,index=2,kind='figure')]
    if kind=='same_columns':b=grid(1,'unknown',12,2)
    if kind=='invalid_grid_duplicate_refs':b=replace(b,fragment_rows=(b.fragment_rows[0],)*6)
    if kind=='too_few_rows':b=grid(1,'unknown',3,8)
    return [a,b]

class RegionAssociationTests(unittest.TestCase):
    def test_frozen_synthetic_matrix(self):
        for c in load(FOLDER/'synthetic_cases.json')['cases']:
            with self.subTest(c=c['id']):
                result=associate(SimpleNamespace(observations=case(c['kind'])))
                status=result[0].disposition if result else 'NO_PROPOSAL'
                self.assertEqual(status,c['expected'])
                self.assertTrue(all(x.disposition==status for x in result))
    def test_original_objects_unchanged(self):
        obs=tuple(case('unique_broader_shared'));v=SimpleNamespace(observations=obs)
        r,=associate(v)
        self.assertEqual((r.shared_fragments,r.anchor_fragments,r.alternative_fragments),(12,12,24))
        self.assertEqual(v.observations,obs)
        self.assertEqual(obs[1].kind,'unknown')
    def test_verification_once_and_stale_rejection(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            inspect_region_associations(*args)
            self.assertEqual(m.call_count,1)
        d,r,c,e=args
        with self.assertRaises(ValueError):inspect_region_associations(d,r,c,replace(e,pages=(e.pages[0]+' ',)))
    def test_deterministic_report(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        self.assertEqual(inspect_region_associations(*args),inspect_region_associations(*args))
