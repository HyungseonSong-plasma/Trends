import unittest
from verification.reference_localization import load
from verification.algorithm_search.runner import PLAN
from verification.algorithm_search.search import Line,SourcePage,configs,generate,additions,pareto

def line(i,b,*,label=None,detached=False,marker=False,blocked=False,words=0):
    return Line((i,0),b,frozenset({(i,0,0,0)}),label,detached,words,marker,marker,blocked)
def page(lines,gutter=None,protected=()):
    return SourcePage('fixture',1,300,300,gutter,tuple(lines),protected,())
def config(family):return {'family':family,'horizontal_gap':4,'vertical_gap':1,'vertical_overlap':.5,'radius':4,'word_limit':1,'seed_marker':'strict'}
class SearchTests(unittest.TestCase):
    def test_sampling(self):
        p=load(PLAN);a=configs(p)
        self.assertEqual(a,configs(p));self.assertEqual(len(a),256)
        self.assertEqual(len({tuple(sorted((k,v) for k,v in x.items() if k!='id')) for x in a}),256)
        self.assertEqual({x['family'] for x in a},{'label','bottom_up','hybrid'})
    def test_families(self):
        a=line(0,(100,40,150,50),marker=True);b=line(1,(110,25,145,35));z=line(2,(180,40,200,50),label='1',detached=True)
        for family in ('label','bottom_up','hybrid'):
            p,_=generate(page([a,b,z]),config(family))
            self.assertIn((0,1,2),[x[0] for x in p])
    def test_blocked_line(self):
        a=line(0,(100,40,150,50),marker=True);b=line(1,(110,45,145,55),blocked=True)
        p,_=generate(page([a,b]),config('bottom_up'));self.assertEqual(p,[])
    def test_gutter(self):
        a=line(0,(100,40,150,50),marker=True);b=line(1,(165,40,185,50))
        p,_=generate(page([a,b],(151,160)),config('bottom_up'))
        self.assertEqual([x[0] for x in p],[(0,)])
    def test_protected(self):
        a=line(0,(100,40,150,50),marker=True);p=page([a],protected=((a.bbox,a.glyphs),))
        out,_=generate(p,config('bottom_up'));self.assertEqual(len(out),1);self.assertEqual(additions(p,out),[])
    def test_pareto(self):
        def r(t,f,w):return {'discovery':{'tp':t,'fp':f},'work':w}
        a,b,c=r(3,1,5),r(2,2,6),r(4,2,5)
        self.assertEqual(pareto([a,b,c]),[a,c])
