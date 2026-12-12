import unittest
from dataclasses import replace
from verification.reference_localization import load
from verification.algorithm_search.exhaustive import V,PLAN
from verification.algorithm_search.registry import enumerate_configs,validate,signature
from verification.algorithm_search.layout_clusters import agglomerate,xy_partition,generate_hierarchy,generate_xy
from verification.algorithm_search.test_search import line,page

def hc(**kw):return {'family':'hierarchical','linkage':'complete','metric':'gap_l1','threshold':1,'word_limit':1,'seed_marker':'strict','label_tolerance':1,**kw}
def xc(**kw):return {'family':'xy_cut','x_gap':2,'y_gap':1,'axis_policy':'largest','word_limit':1,'seed_marker':'strict','label_tolerance':1,**kw}
class LayoutTests(unittest.TestCase):
    def test_registry_extension(self):
        p=load(V);cs=enumerate_configs(p);old=enumerate_configs(load(PLAN))
        self.assertEqual(len(cs),4644);self.assertEqual(len(set(map(signature,cs))),4644)
        self.assertEqual(cs[:3888],old)
        for c in cs:validate(c,p)
        for c in (hc(x_gap=2),xc(linkage='single'),hc(threshold=-1)):
            with self.assertRaises(ValueError):validate(c,p)
    def test_linkages(self):
        boxes={0:(0,0,10,10),1:(15,0,25,10),2:(30,0,40,10)}
        for method,expected in [('single',((0,1,2),)),('complete',((0,1),(2,))),('average',((0,1),(2,)))]:
            self.assertEqual(agglomerate([2,0,1],boxes,method,'gap_l1',.5),(expected,3))
        self.assertEqual(agglomerate([0,1,2],boxes,'average','gap_l1',1.25)[0],((0,1,2),))
    def test_cut(self):
        boxes={0:(0,0,10,10),1:(0,14,10,24),2:(50,0,60,10),3:(50,14,60,24)}
        for policy in ('largest','x_first','y_first'):
            self.assertEqual(xy_partition(list(boxes),boxes,xc(axis_policy=policy,y_gap=.5))[0],((0,1),(2,3)))
        self.assertEqual(xy_partition([0,1],boxes,xc(y_gap=.5))[0],((0,1),))
        self.assertEqual(xy_partition([0,1],boxes,xc(y_gap=.4))[0],((0,),(1,)))
    def test_axis_priority(self):
        # Diagonal singleton projections; thresholds are recomputed per leaf.
        boxes={0:(0,0,10,10),1:(30,0,40,10),2:(0,30,10,40)}
        for policy in ('largest','x_first','y_first'):
            self.assertEqual(xy_partition(list(boxes),boxes,xc(axis_policy=policy))[0],((0,),(1,),(2,)))
    def test_guards(self):
        for fn,c in ((generate_hierarchy,hc()),(generate_xy,xc())):
            a=line(0,(100,40,150,50),marker=True);b=line(1,(110,35,145,45));z=line(2,(180,40,200,50),label='1',detached=True)
            p=page([a,b,z])
            out=fn(p,c);self.assertEqual(out,fn(p,c));self.assertEqual([x[0] for x in out[0]],[(0,1,2)])
            self.assertEqual(fn(page([a,replace(b,blocked=True)]),c)[0],[])
            self.assertEqual(fn(page([a,b,z,line(3,(205,40,225,50),label='2',detached=True)]),c)[0],[])
            with self.assertRaises(ValueError):fn(page([a,replace(b,glyphs=a.glyphs)]),c)
            q=page([a,line(1,(165,40,185,50),marker=True)],(151,160))
            self.assertEqual([x[0] for x in fn(q,c)[0]],[(0,),(1,)])
