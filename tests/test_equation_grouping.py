import unittest
from dataclasses import replace
from unittest.mock import patch
from document.evidence import Evidence
from document.equation_grouping import detect_grouped_equations
from document.equation_detector import detect_native_equations
from verification.equation_design_fixture import fixture,PLAN,load
from verification.equation_grouping_probe import EXTRA,run

class EquationGroupingTests(unittest.TestCase):
    def args(self,ident):
        p=load(EXTRA if ident.startswith('GC') else PLAN)
        return fixture(next(c for c in p['cases'] if c['id']==ident),p['frame'])
    def test_detached_label_roles(self):
        a=self.args('EQ004');o,=detect_grouped_equations(*a)
        self.assertEqual(o.label,'4')
        self.assertEqual([(p.line_ref,p.role,p.text) for p in o.parts],[((0,0),'BODY','a = b'),((1,0),'LABEL','(4)')])
        self.assertEqual(detect_native_equations(*a),())
    def test_multiline_physical_order(self):
        o,=detect_grouped_equations(*self.args('GC010'))
        self.assertEqual(o.label,'40')
        self.assertEqual([p.line_ref for p in o.parts],[(2,0),(1,0),(0,0)])
    def test_no_reused_glyphs(self):
        out=detect_grouped_equations(*self.args('EQ011'))
        self.assertEqual([o.label for o in out],['11','12'])
        refs=[g.ref for o in out for p in o.parts for g in p.glyphs]
        self.assertEqual(len(refs),len(set(refs)))
    def test_conflicting_labels_abstain(self):
        for ident in ('GC003','GC004','EQ020'):
            self.assertEqual(detect_grouped_equations(*self.args(ident)),())
    def test_no_cross_gap_or_prose(self):
        for ident in ('GC002','GC006','GC008','GC009','EQ019'):
            self.assertEqual(detect_grouped_equations(*self.args(ident)),())
    def test_numbered_lines_stay_separate(self):
        self.assertEqual([o.label for o in detect_grouped_equations(*self.args('GC007'))],['37a','37b'])
    def test_one_full_verification(self):
        original=Evidence.verify
        with patch.object(Evidence,'verify',autospec=True,side_effect=original) as m:
            detect_grouped_equations(*self.args('EQ006'))
            self.assertEqual(m.call_count,1)
    def test_invalid_raw_rejected(self):
        d,r,c,e=self.args('EQ006')
        with self.assertRaises(ValueError):
            detect_grouped_equations(d,(replace(r[0],text='changed'),),c,e)
    def test_frozen_required_matrix(self):
        report=run()
        self.assertEqual(report['required_count'],29)
        self.assertEqual(report['required_matches'],29,report['rows'])
