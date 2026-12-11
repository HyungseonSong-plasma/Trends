import unittest
from dataclasses import replace
from unittest.mock import patch
from document.evidence import Evidence
from document.table_reconstruction import recover_rows,reconstruct_table_alternatives
from verification.equation_design_fixture import fixture,PLAN,load

def sample():
    core=tuple(tuple((r,c,0) for c in range(3)) for r in range(3))
    f={(r,c,0):(10+40*c,20+20*r,25+40*c,30+20*r) for r in range(4) for c in range(3)}
    return core,f,(10,10,130,100)
class TableReconstructionTests(unittest.TestCase):
    def test_complete_outer_row(self):
        core,f,env=sample();rows,res=recover_rows(core,f,env)
        self.assertEqual(rows,((( (3,0,0),),((3,1,0),),((3,2,0),)),))
        self.assertEqual(res,())
    def test_missing_cell_no_invention(self):
        core,f,env=sample();del f[3,2,0]
        rows,res=recover_rows(core,f,env)
        self.assertEqual(rows,());self.assertEqual(set(res),{(3,0,0),(3,1,0)})
    def test_multiple_fragments_preserved(self):
        core,f,env=sample();f[3,1,1]=(66,80,75,90)
        rows,res=recover_rows(core,f,env)
        self.assertEqual(rows[0][1],((3,1,0),(3,1,1)));self.assertEqual(res,())
    def test_excluded_region_blocks_recovery(self):
        core,f,env=sample();rows,_=recover_rows(core,f,env,((89,79,110,91),))
        self.assertEqual(rows,())
    def test_verify_once_and_stale_rejection(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            reconstruct_table_alternatives(*args);self.assertEqual(m.call_count,1)
        d,r,c,e=args
        with self.assertRaises(ValueError):reconstruct_table_alternatives(d,r,c,replace(e,pages=(e.pages[0]+' ',)))
