import unittest
from dataclasses import replace
from document.native_geometry import bounding_union
from verification.algorithm_search.test_search import line,page
from verification.reference_localization import load
from verification.ensemble_search.runner import PLAN,front
from verification.ensemble_search.selection import configurations,prepare_candidates,verify_candidate,select,supports

def source():
    return page([line(i,(10+12*i,10,20+12*i,20),marker=True) for i in range(6)])
def candidate(p,*ids):
    return (ids,bounding_union([p.lines[i].bbox for i in ids]),frozenset(g for i in ids for g in p.lines[i].glyphs))
def config(**kw):return {'members':(1,2),'support':'exact','votes':1,'conflict':'abstain',**kw}
F={1:'a',2:'b',3:'c'}
class EnsembleTests(unittest.TestCase):
    def test_space(self):
        p=load(PLAN);cs=configurations(p)
        self.assertEqual(len(cs),6959);self.assertEqual(cs,configurations(p))
        self.assertEqual(len({(c['members'],c['support'],c['votes'],c['conflict']) for c in cs}),len(cs))
    def test_votes_and_tie(self):
        p=source();a=candidate(p,0,1);b=candidate(p,1,2)
        self.assertEqual(select(p,config(votes=2),{1:(a,),2:(a,)},F),((a,(1,2)),))
        self.assertEqual(select(p,config(),{1:(a,),2:(b,)},F),())
        self.assertEqual(select(p,config(members=(1,2,3),conflict='vote_dominance'),{1:(a,),2:(a,),3:(b,)},F),((a,(1,2)),))
        with self.assertRaises(ValueError):select(p,config(),{1:(a,),2:(a,)},{1:'a',2:'a'})
    def test_containment(self):
        p=source();a=candidate(p,0,1,2,3,4);b=candidate(p,0,1,2,3)
        self.assertTrue(supports(p,a,b,'containment80'));self.assertFalse(supports(p,b,a,'containment80'))
        self.assertFalse(supports(p,a,b,'exact'))
        self.assertEqual(select(p,config(support='containment80',votes=2),{1:(a,),2:(b,)},F),((a,(1,2)),))
        self.assertEqual(select(p,config(conflict='containment_dominance'),{1:(a,),2:(b,)},F),((a,(1,)),))
        ls=list(p.lines);ls[4]=replace(ls[4],label='1');q=replace(p,lines=tuple(ls))
        self.assertFalse(supports(q,a,b,'containment80'))
    def test_transitive_conflict(self):
        p=source();a=candidate(p,0,1);b=candidate(p,1,2);d=candidate(p,2,3)
        self.assertEqual(select(p,config(members=(1,2,3)),{1:(a,),2:(b,),3:(d,)},F),())
        self.assertEqual(select(p,config(members=(1,2,3),conflict='vote_dominance'),{1:(a,d),2:(a,d),3:(b,)},F),((a,(1,2)),(d,(1,2))))
    def test_source_guards(self):
        p=source();a=candidate(p,0,1)
        self.assertEqual(verify_candidate(p,a),a)
        self.assertEqual(prepare_candidates(replace(p,protected=((a[1],a[2]),)),[a]),())
        for wrong in ((a[0],a[1],frozenset()),((1,0),a[1],a[2]),(a[0],(0,0,100,100),a[2])):
            with self.assertRaises(ValueError):verify_candidate(p,wrong)
        with self.assertRaises(ValueError):verify_candidate(replace(p,lines=(replace(p.lines[0],blocked=True),*p.lines[1:])),a)
        with self.assertRaises(ValueError):verify_candidate(replace(p,gutter=(20,22)),a)
        before=repr(p);select(p,config(),{1:(a,),2:(a,)},F);self.assertEqual(repr(p),before)
    def test_pareto(self):
        def r(i,t,f,ms,lost=()):return {'config':{'id':i,'members':ms},'metrics':{'tp':t,'fp':f},'lost':lost}
        a,b,c,d=r(1,22,8,(1,2)),r(2,22,8,(1,)),r(3,23,9,(1,2)),r(4,24,7,(1,),('lost',))
        self.assertEqual(front([a,b,c,d]),[c,b])
