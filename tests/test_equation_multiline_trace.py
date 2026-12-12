import unittest
from document.equation_detector import _Line
from verification.equation_multiline_trace import separation,trace_label

def l(i,t,b):return _Line((i,0),(),t,b)

class MultilineTraceTests(unittest.TestCase):
    def test_radius_without_separator(self):
        z=l(0,'(1)',(220,40,240,50));a=l(1,'a = b',(100,20,150,30))
        self.assertEqual(separation(z,(z,),a)['flags'],['FIXED_RADIUS'])
    def test_separator_inside_radius(self):
        z=l(0,'(1)',(220,40,240,50));other=l(1,'(2)',(220,60,240,70));a=l(2,'a = b',(100,54,150,58))
        self.assertEqual(separation(z,(z,other),a)['flags'],['LOWER_LABEL_SEPARATOR'])
    def test_alias_graph_trace(self):
        z=l(0,'(1∗)',(220,40,240,50));a=l(1,'a = b',(100,40,150,50));b=l(2,'x',(155,40,170,50))
        t=trace_label(z,(z,),(z,a,b),{},None,{a.ref,b.ref})
        self.assertEqual(t['grammar'],'ALIAS');self.assertEqual(t['status'],'PROPOSED')
        self.assertEqual(set(t['reached']),{a.ref,b.ref})
    def test_context_blocker_retained(self):
        z=l(0,'(1)',(220,40,240,50));a=l(1,'a = b',(100,40,150,50));b=l(2,'x',(160,40,170,50))
        t=trace_label(z,(z,),(z,a,b),{b.ref:['TABLE_GLYPH_OWNERSHIP']},None,{a.ref})
        self.assertEqual(t['status'],'INTERVENING_OR_EXCLUDED_LINE')
        self.assertEqual(t['union_blockers'],(b.ref,))
        self.assertIn('TABLE_GLYPH_OWNERSHIP',t['lines'][-1]['context_reasons'])
    def test_label_context_no_promotion(self):
        z=l(0,'(1∗)',(220,40,240,50));a=l(1,'a = b',(100,40,150,50))
        self.assertEqual(trace_label(z,(z,),(z,a),{z.ref:['RAW_PARAGRAPH']},None,{a.ref})['status'],'CONTEXT_BLOCKED')

    def test_ordinary_uses_original_grammar(self):
        z=l(0,'(1)',(220,40,240,50));alias=l(1,'(2∗)',(220,60,240,70));a=l(2,'a = b',(100,54,150,58))
        t=trace_label(z,(z,alias),(z,alias,a),{},None,{a.ref})
        self.assertNotIn('LOWER_LABEL_SEPARATOR',t['lines'][0]['separation']['flags'])
