import unittest
from types import SimpleNamespace
from verification.equation_corpus_diagnostic import transition,label_counts,glyph_source
class EquationCorpusDiagnosticTests(unittest.TestCase):
    def test_recovered_lost_retained(self):
        refs=[{'object_id':x} for x in 'abcd']
        def m(xs):return {'matches':[{'reference_id':x} for x in xs]}
        self.assertEqual(transition(m('ab'),m('bc'),refs),{'recovered':['c'],'lost':['a'],'retained':['b'],'still_missed':['d']})
    def test_numbered_label_exact(self):
        r=[{'object_id':'r','label':'1*'},{'object_id':'s','label':None}]
        c=[{'object_id':'x','label':'1'},{'object_id':'y','label':None}]
        m={'matches':[{'reference_id':'r','candidate_id':'x'},{'reference_id':'s','candidate_id':'y'}]}
        self.assertEqual(label_counts(r,c,m),{'numbered_matches':1,'numbered_label_exact':0})
    def test_glyph_source_identity(self):
        ch={'c':'x','bbox':[1,2,3,4],'origin':[1,3]}
        d={'blocks':[{'lines':[{'spans':[{'chars':[ch]}]}]}]}
        g=SimpleNamespace(ref=(0,0,0,0),text='x',bbox=(1,2,3,4),origin=(1,3))
        self.assertTrue(glyph_source(g,d));g.text='y';self.assertFalse(glyph_source(g,d))
        g.text='x';g.ref=(-1,0,0,0);self.assertFalse(glyph_source(g,d))
