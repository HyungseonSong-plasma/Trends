import unittest
from types import SimpleNamespace as S
from dataclasses import replace
from unittest.mock import patch
from document.evidence import Evidence
from document.table_structure import _header_options,_group_options,_unit,inspect_table_structure
from verification.equation_design_fixture import fixture,PLAN,load

def piece(ref,box,text='',refs=()):
    return S(fragment=ref,bbox=box,native_text=text,glyph_refs=refs)
class TableStructureTests(unittest.TestCase):
    def test_merged_header_hypothesis(self):
        ps=[piece((0,i,0),(x,10,x+12,20)) for i,x in enumerate((10,90,130))]
        self.assertEqual([s for _,s in _header_options([(10,40,20,50)],[10,50,90,130],10,ps)],[(0,2),(2,3),(3,4)])
    def test_missing_first_header(self):
        ps=[piece((0,i,0),(x,10,x+12,20)) for i,x in enumerate((90,130))]
        self.assertEqual(_header_options([(10,40,20,50)],[10,50,90,130],10,ps),())
    def test_conflicting_header(self):
        ps=[piece((0,i,0),(x,10,x+12,20)) for i,x in enumerate((10,90,130,91))]
        self.assertEqual(_header_options([(10,40,20,50)],[10,50,90,130],10,ps),())
    def test_unit_literal_glyphs(self):
        t='Rate (m3/s)';refs=tuple((0,0,0,i) for i in range(len(t)))
        d={'blocks':[{'lines':[{'spans':[{'chars':[{'c':c} for c in t]}]}]}]}
        self.assertEqual(_unit(piece((0,0,0),(0,0,10,10),t,refs),d),('m3/s',refs[6:10]))
    def test_groups_partition(self):
        anchors=[piece((1,i,0),(10,y,20,y+10)) for i,y in [(1,30),(2,50),(4,80)]]
        heads=[piece((1,0,0),(15,15,75,25)),piece((1,3,0),(15,65,75,75))]
        self.assertEqual([r for _,r in _group_options(anchors,[10,50,90],10,heads,{h.fragment for h in heads})],[(0,2),(2,3)])
    def test_partial_groups_abstain(self):
        anchors=[piece((1,i,0),(10,y,20,y+10)) for i,y in [(1,30),(2,50),(4,80)]]
        h=piece((1,3,0),(15,65,75,75))
        self.assertEqual(_group_options(anchors,[10,50,90],10,[h],{h.fragment}),())
    def test_verify_once_and_stale_rejection(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            inspect_table_structure(*args);self.assertEqual(m.call_count,1)
        d,r,c,e=args
        with self.assertRaises(ValueError):inspect_table_structure(d,r,c,replace(e,pages=(e.pages[0]+' ',)))
