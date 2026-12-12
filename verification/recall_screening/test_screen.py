import unittest
from dataclasses import replace
from .screen import Features,passes,masks,kept_mask,edges,matching,configurations,complexity,generate
from verification.recall_first.test_generation import native
from verification.algorithm_search.test_search import page
from verification.reference_localization import ROOT,load,match

class ScreenTests(unittest.TestCase):
    def test_space(self):
        cs=configurations(load(ROOT/'rev04e05z_d4/evaluation_plan.json'))
        self.assertEqual(len(cs),960);self.assertEqual(sum(complexity(c)==0 for c in cs),1)
    def test_gates(self):
        f=Features(4,True,False,1,8,1,False)
        self.assertTrue(passes(f,'mean_words',2));self.assertFalse(passes(f,'mean_words',1))
        self.assertTrue(passes(f,'seed','strict_or_label'));self.assertFalse(passes(replace(f,labels=0),'seed','strict_or_label'))
        self.assertTrue(passes(f,'blocked','not_all_blocked'));self.assertFalse(passes(f,'blocked','none_blocked'))
        self.assertFalse(passes(f,'gutter','within_column'));self.assertTrue(passes(f,'labels','at_most_one'))
    def test_masks(self):
        fs=[Features(1,False,False,0,0,0,True),Features(2,True,True,1,1,0,True)]
        ms=masks(fs,{'max_lines':[1,2],'seed':['all','label']})
        self.assertEqual(kept_mask(ms,{'max_lines':2,'seed':'label'},2),2)
        self.assertEqual(kept_mask(ms,{'max_lines':1,'seed':'label'},2),0)
    def test_matching(self):
        refs=[{'object_id':'a','bbox':[0,0,10,10]},{'object_id':'b','bbox':[0,0,12,10]}]
        boxes=[[0,0,10,10],[0,0,8,10]]
        es=edges(refs,boxes)
        for mask in range(4):
            count,owners=matching(es,mask)
            m=match(refs,[{'object_id':str(i),'bbox':b} for i,b in enumerate(boxes) if mask>>i&1])
            self.assertEqual(len(owners),m['tp'])
            self.assertEqual({refs[i]['object_id'] for i in owners.values()},{x['reference_id'] for x in m['matches']})
    def test_source(self):
        p=page([native(0,(10,10,20,20),True),native(1,(25,10,35,20))])
        pool,keys,fs=generate(p)
        self.assertEqual(len(keys),3);self.assertEqual(sum(f.blocked>0 for f in fs),2)
        self.assertEqual(generate(p)[1],keys)
