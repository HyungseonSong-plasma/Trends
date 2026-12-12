import unittest
from dataclasses import replace
from unittest.mock import patch
from document.evidence import Evidence
from document.table_completion import _options,complete_table_fragments
from verification.equation_design_fixture import fixture,PLAN,load

def data():
    rows=((((0,0,0),),((1,10,0),),((2,0,0),)),(((0,1,0),),((1,20,0),),((2,1,0),)))
    f={(0,0,0):(10,20,20,30),(1,10,0):(40,20,60,30),(2,0,0):(90,20,100,30),
       (0,1,0):(10,40,20,50),(1,20,0):(40,40,60,50),(2,1,0):(90,40,100,50)}
    return rows,f
class TableCompletionTests(unittest.TestCase):
    def test_detached_script(self):
        rows,f=data();ref=(1,11,0);f[ref]=(55,27,58,32)
        self.assertEqual(_options(rows,f,ref,()),((0,1),))
    def test_outer_boundary_extension(self):
        rows,f=data();ref=(1,21,0);f[ref]=(59,44,80,52)
        self.assertEqual(_options(rows,f,ref,()),((1,1),))
    def test_other_block_or_distant_native_line(self):
        rows,f=data()
        for ref in ((3,11,0),(1,13,0)):
            f[ref]=(55,27,58,32);self.assertEqual(_options(rows,f,ref,()),())
    def test_cross_column_and_gap(self):
        rows,f=data();ref=(1,11,0)
        for box in ((60,20,90,30),(70,20,75,30)):
            f[ref]=box;self.assertEqual(_options(rows,f,ref,()),())
    def test_ambiguous_rows(self):
        rows,f=data();f[0,1,0]=(10,30,20,40);ref=(1,11,0);f[ref]=(55,27,58,33)
        self.assertEqual(_options(rows,f,ref,()),())
    def test_excluded_region(self):
        rows,f=data();ref=(1,11,0);f[ref]=(55,27,58,32)
        self.assertEqual(_options(rows,f,ref,((50,26,60,35),)),())
    def test_verify_once_and_stale_rejection(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            complete_table_fragments(*args);self.assertEqual(m.call_count,1)
        d,r,c,e=args
        with self.assertRaises(ValueError):complete_table_fragments(d,r,c,replace(e,pages=(e.pages[0]+' ',)))
