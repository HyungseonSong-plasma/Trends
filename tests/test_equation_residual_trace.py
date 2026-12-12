import unittest
from document.equation_detector import _Line
from verification.equation_residual_trace import gate_trace,label_piece

def l(i,t,b):return _Line((i,0),(),t,b)
class ResidualTraceTests(unittest.TestCase):
    def test_label_pieces(self):
        self.assertEqual(label_piece('(13'),'(13')
        self.assertEqual(label_piece('*)'),'*)')
        self.assertIsNone(label_piece('a = b'))
        self.assertIsNone(label_piece('text'))
    def test_window_and_graph(self):
        a=l(0,'a = b',(70,40,100,50));b=l(1,'c',(130,40,150,50));c=l(2,'d',(130,90,150,100));z=l(3,'(1)',(220,40,240,50))
        s,g,r,_=gate_trace(z,(z,),(a,b,c,z),{},None)
        self.assertEqual(s,'PROPOSED')
        self.assertEqual(r,((0,0),(1,0)))
        self.assertIn('VERTICAL_WINDOW',g[c.ref]['exclusions'])
        self.assertFalse(g[a.ref]['direct_edge'])
    def test_context_and_union_blocker(self):
        a=l(0,'a = b',(100,40,150,50));b=l(1,'c',(160,40,180,50));z=l(2,'(1)',(220,40,240,50))
        s,g,r,blocked=gate_trace(z,(z,),(a,b,z),{b.ref:['CONTEXT']},None)
        self.assertEqual(s,'INTERVENING_OR_EXCLUDED_LINE')
        self.assertIn(b.ref,blocked)
        self.assertIn('CONTEXT',g[b.ref]['exclusions'])
    def test_no_math(self):
        a=l(0,'a',(160,40,180,50));z=l(1,'(1)',(220,40,240,50))
        self.assertEqual(gate_trace(z,(z,),(a,z),{},None)[0],'NO_MATH_SEED')
