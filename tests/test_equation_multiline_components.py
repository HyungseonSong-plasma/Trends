import unittest
from unittest.mock import patch
from document.equation_detector import _Line
from document.equation_unicode_labels import _PATTERN,inspect_unicode_labels
from document.equation_multiline_components import component_neighborhood,inspect_multiline_components
from document.evidence import Evidence
from verification.equation_design_fixture import fixture,PLAN,load
from pathlib import Path

class ComponentTests(unittest.TestCase):
    def test_frozen_components(self):
        path=Path(__file__).resolve().parents[1]/'verification/rev04e05s2/fixtures_corrected.json'
        for case in load(path)['cases']:
            with self.subTest(id=case['id']):
                lines=tuple(_Line((i,0),(),x['text'],tuple(x['bbox'])) for i,x in enumerate(case['lines']))
                label=lines[case['label']]
                labels=tuple(l for l in lines if _PATTERN.fullmatch(l.text.strip()))
                status,_,group=component_neighborhood(label,labels,lines,{(i,0) for i in case.get('blocked',[])},case.get('gutter'))
                self.assertEqual(status,case['expected'])
                self.assertEqual([l.ref[0] for l in group if l is not label],case['body'])
    def test_baseline_and_one_snapshot(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        baseline=inspect_unicode_labels(*args)
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            r=inspect_multiline_components(*args)
            self.assertEqual(m.call_count,1)
        self.assertEqual(r.baseline,baseline)
        self.assertEqual(r,inspect_multiline_components(*args))
