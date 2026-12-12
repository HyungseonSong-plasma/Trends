import unittest
from dataclasses import replace
from verification.ensemble_search.test_selection import source,candidate
from .runner import retain,front,dominates,merge_diagnostics
class ResearchTests(unittest.TestCase):
    def test_protect_anchor(self):
        p=source();a=candidate(p,0,1);b=candidate(p,1,2);c=candidate(p,3)
        self.assertEqual(retain(p,[a,b,c],[a],'all'),(c,))
        self.assertEqual(retain(p,[c],[a],'native_label'),())
        q=replace(p,lines=tuple(replace(l,label='1') if i==3 else l for i,l in enumerate(p.lines)))
        self.assertEqual(retain(q,[c],[a],'native_label'),(c,))
    def test_pareto(self):
        def row(i,t,f,lost=()):return {'detector':{'id':i},'anchor':263,'gate':'all','metrics':{'tp':t,'fp':f},'lost':lost}
        a,b,c,d=row(0,42,14),row(1,44,15),row(2,43,14),row(3,45,13,('lost',))
        self.assertEqual(front([a,b,c,d]),[b,c])
        self.assertTrue(dominates(c,a));self.assertFalse(dominates(b,a));self.assertFalse(dominates(d,a))
    def test_diagnostic_max(self):
        a={};merge_diagnostics(a,{'r':{'raw':.7,'safe':.2}});merge_diagnostics(a,{'r':{'raw':.5,'safe':.4}})
        self.assertEqual(a,{'r':{'raw':.7,'safe':.4}})
