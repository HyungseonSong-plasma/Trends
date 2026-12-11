import json
import unittest
from dataclasses import replace
from unittest.mock import patch
from core.contracts import RawBlock
from document.evidence import Evidence,digest
from document.integrated_parser import IntegratedParser
from document.equation_grouping import detect_grouped_equations
from document.equation_context import assess_grouped_equations
from verification.equation_design_fixture import fixture,PLAN,load
from verification.equation_context_probe import CONTEXT,run

class EquationContextTests(unittest.TestCase):
    def args(self,ident):
        p=load(CONTEXT if ident.startswith('DC') else PLAN)
        return fixture(next(c for c in p['cases'] if c['id']==ident),p['frame'])
    def test_table_false_positive_suppressed(self):
        args=self.args('EQ018')
        self.assertEqual(len(detect_grouped_equations(*args)),2)
        r=assess_grouped_equations(*args)
        self.assertEqual(r.candidates,())
        self.assertIn('ALIGNED_TABLE_ROWS',{x.reason for x in r.abstentions})
    def test_no_whole_column_exclusion(self):
        for ident,label in [('DC002','43'),('DC007','51')]:
            r=assess_grouped_equations(*self.args(ident))
            self.assertEqual([o.label for o in r.candidates],[label])
    def test_not_every_numeric_neighbor_is_table(self):
        for ident,labels in [('DC005',['46']),('DC006',['47','48'])]:
            self.assertEqual([o.label for o in assess_grouped_equations(*self.args(ident)).candidates],labels)
    def test_caption_scope(self):
        self.assertEqual(assess_grouped_equations(*self.args('DC003')).candidates,())
        self.assertEqual([o.label for o in assess_grouped_equations(*self.args('DC004')).candidates],['45'])
    def test_competing_labels_recorded(self):
        r=assess_grouped_equations(*self.args('DC008'))
        self.assertEqual(r.candidates,())
        a,=[x for x in r.abstentions if x.reason=='COMPETING_LABELS']
        self.assertEqual(set(a.competing_labels),{'52a','52b'})
        self.assertEqual(set(a.evidence_line_refs),{(1,0),(2,0)})
    def test_shared_label_and_incomplete_chain(self):
        for ident,reason in [('DC009','SHARED_LABEL'),('DC010','INCOMPLETE_CHAIN')]:
            r=assess_grouped_equations(*self.args(ident))
            self.assertEqual(r.candidates,())
            self.assertIn(reason,{x.reason for x in r.abstentions})
    def test_raster_and_semantic_region_context(self):
        for caption,reason in [('Ordinary text.','RASTER_CONTEXT'),('Fig. 1. Plot.','SEMANTIC_REGION_CONTEXT')]:
            frame={'width':200,'height':200}
            case={'id':'RASTER','blocks':[[{'text':caption,'bbox':[20,115,160,125]}],[{'text':'u = v (61)','bbox':[30,30,130,40]}]]}
            _,raw,_,e=fixture(case,frame)
            p=replace(raw[0],blocks=raw[0].blocks+(RawBlock(2,'raster_image',(20,20,160,110)),))
            detail=json.loads(e.pages[0])['detail']
            parser=IntegratedParser();doc,_,e=parser.parse('s','r',(p,),((p,detail,()),))
            r=assess_grouped_equations(doc,(p,),parser.configuration(),e)
            self.assertEqual(r.candidates,())
            self.assertIn(reason,{x.reason for x in r.abstentions})
            self.assertTrue(all(a.record_sha256==digest(e.pages[0]) for a in r.abstentions))
            self.assertTrue(any(a.reason=='RASTER_CONTEXT' and a.raw_block_ordinals==(2,) for a in r.abstentions))
            if reason=='SEMANTIC_REGION_CONTEXT':
                rec=json.loads(e.pages[0]);self.assertTrue(any(a.semantic_region_indices and all(rec['semantic']['regions'][i]['kind']=='figure' for i in a.semantic_region_indices) for a in r.abstentions))
    def test_verify_once_and_reject_tamper(self):
        args=self.args('EQ018')
        original=Evidence.verify
        with patch.object(Evidence,'verify',autospec=True,side_effect=original) as m:
            assess_grouped_equations(*args)
            self.assertEqual(m.call_count,1)
        d,p,c,e=args
        with self.assertRaises(ValueError):assess_grouped_equations(d,p,c,replace(e,pages=(e.pages[0]+' ',)))
    def test_frozen_matrix(self):
        r=run();self.assertEqual(r['required_count'],42)
        self.assertEqual(r['required_matches'],42,r['rows'])
    def test_context_observation_not_candidate_abstention(self):
        r=assess_grouped_equations(*self.args('EQ018'))
        self.assertTrue(any(x.status=='OBSERVED' and x.disposition=='CONTEXT_OBSERVATION' for x in r.abstentions))
        self.assertEqual({x.line_refs for x in r.abstentions if x.disposition=='CANDIDATE_ABSTENTION'}, {((1,0),),((1,1),)})
    def test_caption_anchor_not_reported_as_rejected_equation(self):
        r=assess_grouped_equations(*self.args('DC004'))
        self.assertEqual([x.label for x in r.candidates],['45'])
        self.assertTrue(r.abstentions)
        self.assertTrue(all(x.status=='OBSERVED' for x in r.abstentions))
    def test_previous_experimental_api_exact_output(self):
        self.assertEqual(run()['c_api_matches'],30)
