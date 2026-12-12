import unittest
from dataclasses import replace,asdict
from unittest.mock import patch
from document.equation_detector import detect_native_equations
from document.evidence import Evidence,canonical,digest
from document.equations import extract_equations
from verification.equation_design_fixture import fixture,PLAN,load

class NativeDetectorTests(unittest.TestCase):
    def setUp(self):
        self.plan=load(PLAN)
    def args(self,ident):
        return fixture(next(c for c in self.plan['cases'] if c['id']==ident),self.plan['frame'])
    def test_starred_label_and_literal_source(self):
        a=self.args('EQ003');o,=detect_native_equations(*a)
        self.assertEqual((o.label,o.text,o.line_ref),('3*','x = y (3*)',(0,0)))
        self.assertEqual([g.ref for g in o.glyphs],[(0,0,0,i) for i in range(len(o.text))])
        self.assertEqual(o.record_sha256,digest(a[3].pages[0]))
        self.assertEqual(extract_equations(*a),())
    def test_mixed_block_exact_subset(self):
        o,=detect_native_equations(*self.args('EQ009'))
        self.assertEqual((o.line_ref,o.text),((0,1),'a = b (9)'))
        self.assertEqual(o.raw_ordinal_options,(0,))
    def test_two_equations_same_block(self):
        result=detect_native_equations(*self.args('EQ010'))
        self.assertEqual([(o.label,o.line_ref) for o in result],[('10a',(0,0)),('10b',(0,1))])
    def test_unnumbered_needs_display_context(self):
        o,=detect_native_equations(*self.args('EQ007'))
        self.assertIsNone(o.label)
        self.assertEqual(detect_native_equations(*self.args('EQ004')),())
    def test_no_arbitrary_association(self):
        for ident in ('EQ019','EQ020'):
            self.assertEqual(detect_native_equations(*self.args(ident)),())
    def test_different_coordinates_and_suffix(self):
        frame={'width':800,'height':400}
        case={'id':'INDEPENDENT','blocks':[[{'text':'u = v (37B*)','bbox':[400,160,680,175]}]]}
        o,=detect_native_equations(*fixture(case,frame))
        self.assertEqual((o.label,o.bbox),('37B*',(400,160,680,175)))
    def test_each_invocation_verifies_and_rejects_stale(self):
        doc,raw,conf,e=self.args('EQ001')
        original=Evidence.verify
        with patch.object(Evidence,'verify',autospec=True,side_effect=original) as m:
            detect_native_equations(doc,raw,conf,e);detect_native_equations(doc,raw,conf,e)
            self.assertEqual(m.call_count,2)
        with self.assertRaises(ValueError):
            detect_native_equations(doc,(replace(raw[0],text='changed'),),conf,e)
    def test_tampered_evidence(self):
        doc,raw,conf,e=self.args('EQ001')
        with self.assertRaises(ValueError):
            detect_native_equations(doc,raw,conf,replace(e,pages=(e.pages[0]+' ',)))
    def test_no_mutation(self):
        doc,raw,conf,e=self.args('EQ007')
        before=canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)])
        self.assertEqual(detect_native_equations(doc,raw,conf,e),detect_native_equations(doc,raw,conf,e))
        self.assertEqual(before,canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
