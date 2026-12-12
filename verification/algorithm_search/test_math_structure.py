import unittest
from dataclasses import replace
from verification.reference_localization import load
from verification.algorithm_search.exhaustive import W,V
from verification.algorithm_search.registry import enumerate_configs,validate,signature
from verification.algorithm_search.math_structure import Feature,glyph_role,typed_relations,analyze
from verification.algorithm_search.test_search import line,page

def c(**kw):return {'family':'math_structure','relation_profile':'full','horizontal_gap':3,'vertical_gap':1.5,'script_ratio':.85,'word_limit':1,'seed_policy':'relation','label_tolerance':1,**kw}
def l(i,b,role='symbol',*,origin=None,marker=False,blocked=False):
    x=line(i,b,marker=marker,blocked=blocked)
    return replace(x,features=(Feature((i,0,0,0),b,(b[0],b[3] if origin is None else origin),role),))
class MathStructureTests(unittest.TestCase):
    def test_registry(self):
        p=load(W);cs=enumerate_configs(p);self.assertEqual(len(cs),5004)
        self.assertEqual(cs[:4644],enumerate_configs(load(V)))
        self.assertEqual(len(set(map(signature,cs))),5004)
        for x in cs:validate(x,p)
        with self.assertRaises(ValueError):validate(c(relation_profile='baseline'),p)
    def test_roles(self):
        for x,y in [('=','relation'),('−','bar'),('∑','operator'),('(','open'),(')','close'),('2','digit'),('α','symbol'),(' ','space')]:self.assertEqual(glyph_role(x),y)
    def test_fraction(self):
        a=l(0,(100,40,130,50));b=l(1,(98,52,132,53),'bar');d=l(2,(100,55,130,65))
        p=page([a,b,d]);out,_,ev=analyze(p,c())
        self.assertEqual([q[0] for q in out],[(0,1,2)])
        self.assertIn(('fraction',(0,1,2)),ev[(0,1,2)])
        self.assertNotIn('fraction',{x[0] for x in typed_relations(page([a,replace(b,features=()),d]),c())[0]})
        self.assertNotIn('fraction',{x[0] for x in typed_relations(page([a,b,d,l(3,(102,28,128,38))]),c())[0]})
    def test_script(self):
        a=l(0,(100,40,115,50),origin=49);b=l(1,(114,35,120,41),'digit',origin=40)
        p=page([a,b]);self.assertIn(('superscript',(0,1)),typed_relations(p,c())[0])
        self.assertNotIn('superscript',{x[0] for x in typed_relations(p,c(relation_profile='baseline',script_ratio=.65))[0]})
        self.assertNotIn('superscript',{x[0] for x in typed_relations(page([a,replace(b,features=(Feature((1,0,0,0),b.bbox,(114,49),'digit'),))]),c())[0]})
    def test_operator(self):
        a=l(0,(100,40,120,50),'relation',marker=True);b=l(1,(125,40,145,50))
        self.assertIn(('operator_bridge',(0,1)),typed_relations(page([a,b]),c())[0])
        self.assertEqual(typed_relations(page([replace(a,features=()),b]),c())[0],())
    def test_brackets(self):
        a=l(0,(100,40,104,50),'open');b=l(1,(106,40,120,50));d=l(2,(122,40,126,50),'close')
        self.assertIn(('bracket_enclosure',(0,1,2)),typed_relations(page([a,b,d]),c())[0])
        self.assertNotIn('bracket_enclosure',{x[0] for x in typed_relations(page([a,b,d]),c(relation_profile='fraction_script'))[0]})
    def test_context_and_source(self):
        a=l(0,(100,40,120,50),'relation',marker=True);b=l(1,(125,40,145,50))
        z=line(2,(180,40,195,50),label='1',detached=True)
        p=page([a,b,z]);q=analyze(p,c());self.assertEqual(q,analyze(p,c()));self.assertEqual([x[0] for x in q[0]],[(0,1,2)])
        self.assertEqual(analyze(page([a,replace(b,blocked=True),z]),c())[0],[])
        self.assertEqual(analyze(page([a,b,z,line(3,(205,40,220,50),label='2',detached=True)]),c())[0],[])
        self.assertEqual(typed_relations(page([a,b],(121,124)),c())[0],())
        with self.assertRaises(ValueError):analyze(page([a,replace(b,glyphs=a.glyphs)]),c())
