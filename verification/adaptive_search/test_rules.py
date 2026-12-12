import unittest
from dataclasses import replace
from verification.algorithm_search.test_search import line,page
from verification.ensemble_search.test_selection import source,candidate
from verification.reference_localization import load
from verification.adaptive_search.runner import PLAN,front
from verification.adaptive_search.rules import configurations,route_features,route,describe,Evidence,reasons,screen,complexity

def c(**kw):return {'id':0,'route':{'test':'always','yes':6,'no':6},'label_support':'all','max_mean_words':None,'min_strict_fraction':0,'max_body_lines':24,**kw}
class RuleTests(unittest.TestCase):
    def test_space(self):
        p=load(PLAN);cs=configurations(p);self.assertEqual(len(cs),972);self.assertEqual(cs,configurations(p))
        self.assertEqual(len({(x['route']['id'],x['label_support'],x['max_mean_words'],x['min_strict_fraction'],x['max_body_lines']) for x in cs}),972)
        self.assertEqual(sum(complexity(x)==0 and x['route']['test']=='always' for x in cs),3)
    def test_routes(self):
        p=source();f=route_features(p);self.assertTrue(f['markers4']);self.assertFalse(f['labels2']);self.assertFalse(f['gutter'])
        q=replace(p,gutter=(30,31));self.assertTrue(route_features(q)['gutter'])
        for v in (True,False):
            self.assertEqual(route({'labels2':v},{'test':'labels2','yes':1080,'no':6}),1080 if v else 6)
        z=page([line(0,(10,10,20,20),label='1',detached=True),line(1,(10,30,20,40),label='2',detached=True,blocked=True)])
        self.assertFalse(route_features(z)['labels2'])
    def test_agreement_and_source(self):
        p=source();a=candidate(p,0,1);e=describe(p,a,{1:(a,),2:(a,),3:(a,)},{1:'graph',2:'graph',3:'density'})
        self.assertEqual(e.families,('density','graph'))
        self.assertEqual(e.body_lines,2);self.assertEqual(e.markers,2)
        with self.assertRaises(ValueError):describe(replace(p,protected=((a[1],a[2]),)),a,{},{})
    def test_gates(self):
        e=Evidence(False,('a',),4,4,2)
        self.assertEqual(reasons(e,c(max_mean_words=1,min_strict_fraction=.5,max_body_lines=4)),())
        self.assertEqual(reasons(e,c(label_support='label',max_body_lines=3)),('LABEL_OR_AGREEMENT','BODY_COUNT'))
        self.assertEqual(reasons(replace(e,words=5,markers=1),c(max_mean_words=1,min_strict_fraction=.5)),('WORD_LIMIT','MARKER_FRACTION'))
        self.assertEqual(reasons(replace(e,labeled=True),c(label_support='label_or_agreement2')),())
        self.assertEqual(reasons(replace(e,families=('a','b')),c(label_support='agreement2')),())
        self.assertEqual(reasons(replace(e,body_lines=0),c()),('BODY_COUNT',))
    def test_screen(self):
        e=Evidence(True,('a',),1,0,1);q={'route':{'test':'gutter','yes':1080,'no':6},**{k:v for k,v in c().items() if k!='route'}}
        self.assertEqual(screen(q,{'gutter':True},{6:(),1080:(('a',e),)}),(1080,(('a',e,()),)))
    def test_front(self):
        def r(i,t,f,lost=(),**kw):return {'config':c(id=i,**kw),'metrics':{'tp':t,'fp':f},'lost':lost}
        a,b,d,e=r(0,24,11),r(1,23,8),r(2,23,8,label_support='label'),r(3,25,7,('lost',))
        self.assertEqual(front([a,b,d,e]),[a,b])
