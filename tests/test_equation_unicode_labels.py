import unittest
from unittest.mock import patch
from document.evidence import Evidence
from document.equation_detector import _Line
from document.equation_label_seeds import _body_allowed,_neighborhood
from document.equation_unicode_labels import alias_label,_PATTERN,inspect_unicode_labels
from document.equation_containment import reconcile_containing_equations
from verification.equation_design_fixture import fixture,PLAN,load
from verification.equation_unicode_labels_probe import PLAN as RPLAN

class UnicodeLabelTests(unittest.TestCase):
    def test_frozen_alias_matrix(self):
        for text,expected in load(RPLAN.parent/'fixtures.json')['cases']:
            with self.subTest(text=text):self.assertEqual(alias_label(text),expected)
    def test_no_body_normalization(self):
        body=_Line((0,0),(),'a ∗ b = c',(100,40,150,50))
        label=_Line((1,0),(),'(13∗)',(220,40,240,50))
        self.assertTrue(_body_allowed(body,_PATTERN))
        self.assertFalse(_body_allowed(label,_PATTERN))
        status,_,group=_neighborhood(label,(label,),(body,label),set(),None,_PATTERN)
        self.assertEqual(status,'PROPOSED');self.assertEqual(group,(body,label))
        self.assertEqual(group[0].text,'a ∗ b = c')
    def test_verify_once_and_baseline(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            r=inspect_unicode_labels(*args);self.assertEqual(m.call_count,1)
        self.assertEqual(r.baseline,reconcile_containing_equations(*args))
        self.assertEqual(r,inspect_unicode_labels(*args))
