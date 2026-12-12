import unittest
from dataclasses import replace
from verification.reference_localization import load
from verification.algorithm_search.exhaustive import PLAN,representatives
from verification.algorithm_search.registry import enumerate_configs,signature,validate,dispatch
from verification.algorithm_search.density import clusters,generate_density
from verification.algorithm_search.test_search import line,page

def config(**kwargs):return {'family':'dbscan','epsilon':1,'min_samples':1,'metric':'gap_l2','word_limit':1,'seed_marker':'strict','label_tolerance':1,**kwargs}
class RegistryTests(unittest.TestCase):
    def test_exact_space(self):
        p=load(PLAN);cs=enumerate_configs(p)
        self.assertEqual(len(cs),3888);self.assertEqual(len(set(map(signature,cs))),3888)
        self.assertEqual(cs,enumerate_configs(p))
        for c in cs:validate(c,p)
        for c in (config(radius=2),config(epsilon=-1),config(min_samples=True)):
            with self.assertRaises(ValueError):validate(c,p)
    def test_noise(self):
        a=line(0,(100,40,150,50),marker=True)
        self.assertEqual(generate_density(page([a]),config(min_samples=2))[0],[])
    def test_core_and_label(self):
        a=line(0,(100,40,150,50),marker=True);b=line(1,(110,25,145,35));z=line(2,(180,40,200,50),label='1',detached=True)
        p=page([a,b,z]);q=generate_density(p,config(min_samples=2))
        self.assertEqual(q,generate_density(p,config(min_samples=2)))
        self.assertEqual([r[0] for r in q[0]],[(0,1,2)])
    def test_ambiguous_border(self):
        n={i:{i} for i in range(9)}
        for a,b in ((0,1),(0,2),(0,3),(1,2),(1,3),(2,3),(4,5),(4,6),(4,7),(5,6),(5,7),(6,7),(0,8),(4,8)):
            n[a].add(b);n[b].add(a)
        self.assertEqual(clusters(n,4),())
    def test_context_gutter_and_label_conflicts(self):
        a=line(0,(100,40,150,50),marker=True);b=line(1,(110,45,145,55),blocked=True)
        self.assertEqual(generate_density(page([a,b]),config())[0],[])
        b=line(1,(165,40,185,50))
        self.assertEqual([r[0] for r in generate_density(page([a,b],(151,160)),config())[0]],[(0,)])
        z=line(2,(180,40,200,50),label='1',detached=True);y=line(3,(210,40,230,50),label='2',detached=True)
        self.assertEqual(generate_density(page([a,z,y]),config())[0],[])
    def test_duplicate_glyph(self):
        a=line(0,(100,40,150,50),marker=True);b=replace(line(1,(110,25,145,35)),glyphs=a.glyphs)
        with self.assertRaises(ValueError):generate_density(page([a,b]),config())
    def test_separate_fronts(self):
        def r(i,t,f,lost=()):return {'config':{'id':i},'discovery':{'tp':t,'fp':f},'safe_additive':{'tp':t,'fp':f},'lost':lost,'work':1}
        a,b,c=r(0,4,2),r(1,3,0),r(2,5,0,('lost',))
        self.assertEqual(representatives([a,b,c],'discovery'),[c])
        self.assertEqual(representatives([a,b,c],'safe_additive'),[a,b])
