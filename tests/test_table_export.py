import unittest
from unittest.mock import patch
from document.evidence import Evidence
from document.table_export import _build,_piece,_partition,export_tables,verify_table_export
from verification.equation_design_fixture import fixture,PLAN,load

def data():
    box=(10,10,20,20);ref=(0,0,0)
    d={'blocks':[{'lines':[{'spans':[{'font':'Test','size':10,'flags':0,'chars':[{'c':'x','bbox':box,'origin':(10,19)}]}]}]}]}
    return ref,{'fragments':[{'source':ref,'bbox':box}],'detail':d}
class TableExportTests(unittest.TestCase):
    def test_literal_geometry(self):
        ref,r=data();p=_piece(ref,{ref:r['fragments'][0]['bbox']},r['detail'])
        self.assertEqual(p['native_text'],'x');self.assertEqual(p['glyphs'][0]['origin'],(10,19))
    def test_build_ledger(self):
        ref,r=data();p=_build({},[('CORE',[[ref]])],[],[],[(ref,'BASELINE',((0,0),),False)],r)
        self.assertEqual(p['shape'],(1,1));self.assertEqual(p['fragment_ledger'][0]['owner'],('BODY',0,0))
    def test_duplicate_ownership(self):
        ref,r=data()
        with self.assertRaises(ValueError):_build({},[('CORE',[[ref],[ref]])],[],[],[],r)
    def test_incomplete_ledger(self):
        ref,r=data()
        with self.assertRaises(ValueError):_build({},[('CORE',[[ref]])],[],[],[],r)
    def test_wrong_ledger_owner(self):
        ref,r=data()
        with self.assertRaises(ValueError):_build({},[('CORE',[[ref]])],[],[],[(ref,'BASELINE',((0,1),),False)],r)
    def test_partitions(self):
        self.assertTrue(_partition([(0,2),(2,3)],3));self.assertFalse(_partition([(0,2),(1,3)],3));self.assertFalse(_partition([(1,3)],3))
    def test_verify_once_and_reject_fake_export(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            self.assertEqual(export_tables(*args),());self.assertEqual(m.call_count,1)
        with self.assertRaises(ValueError):verify_table_export('{"fake":true}',*args)
