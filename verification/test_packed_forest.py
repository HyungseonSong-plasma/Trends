import unittest,json
from math_engine.source import canonical,digest
from math_engine.forest_composition import compose
from math_engine.packed_forest import factors,represented,substitutions,pack,linear
from verification.test_forest_composition import fixture,alt,script,leaf,node
from math_engine.layout import LayoutNode,LayoutSlot

def L(k):return ("LEAF",str(k))
def N(k,**slots):return ("NODE",k,tuple(sorted(slots.items())))
class PackedTests(unittest.TestCase):
    def test_twenty_independent_binary_choices(self):
        trees={}
        for i in range(20):
            for k in ("upper","lower"):
                t=N("SCRIPT_LAYOUT",base=(L(2*i),),**{k:(L(2*i+1),)})
                trees[digest(t)]=t
        out=factors(trees)
        self.assertEqual(out["combination_count"],2**20)
        self.assertEqual(len(out["components"]),20)
        self.assertEqual(out["local_choice_count"],40)
        combo=tuple(c["choices"][0][0] for c in out["components"])
        self.assertTrue(represented(combo,out,trees))
        self.assertFalse(represented(combo[:-1],out,trees))
    def test_bounded_component(self):
        trees={}
        for i in range(3):
            t=N("SCRIPT_LAYOUT",base=(L(0),),upper=(L(i+1),))
            trees[digest(t)]=t
        out=factors(trees,max_solutions=1)
        self.assertEqual(out["status"],"INCOMPLETE")
        self.assertIsNone(out["combination_count"])
        self.assertTrue(all(represented((k,),out,trees) for k in trees))
    def test_slot_order_and_boundary(self):
        child=N("SCRIPT_LAYOUT",base=(L(1),),upper=(L(2),))
        seq=N("SEQUENCE_LAYOUT",items=(L(0),L(1),L(2),L(3)))
        self.assertEqual(substitutions(seq,child),( (("items",1),N("SEQUENCE_LAYOUT",items=(L(0),child,L(3)))),))
        for outer in (N("SEQUENCE_LAYOUT",items=(L(0),L(2),L(1))),N("FRACTION_LAYOUT",numerator=(L(0),L(1)),denominator=(L(2),),rule=(L(3),)),N("SCRIPT_LAYOUT",base=(L(1),L(2)),upper=(L(3),))):
            self.assertFalse(substitutions(outer,child))
    def test_nested_slot_substitution(self):
        child=N("SCRIPT_LAYOUT",base=(L(1),),lower=(L(2),))
        seq=N("SEQUENCE_LAYOUT",items=(L(1),L(2),L(3)))
        root=N("ROOT_LAYOUT",operator=(L(0),),scope=(seq,))
        result=substitutions(root,child)
        self.assertEqual(result[0][0],("scope",0,"items",0))
        self.assertEqual(result[0][1],N("ROOT_LAYOUT",operator=(L(0),),scope=(N("SEQUENCE_LAYOUT",items=(child,L(3))),)))
    def test_pack_exact_prior_and_new_alternative(self):
        outer=LayoutNode("outer","SEQUENCE_LAYOUT",(LayoutSlot("items",(leaf(0),leaf(1),leaf(2))),))
        r=fixture(alt("a",[script("a",0,1)],["a"],{0,1}),alt("b",[outer],["outer"],{0,1,2}))
        prior=json.loads(canonical(compose(r)))
        out=pack(r,prior)
        self.assertEqual(out["base_factors"]["combination_count"],2)
        self.assertEqual(out["expanded_factors"]["combination_count"],3)
        self.assertEqual(len(out["new_hypotheses"]),1)
        self.assertEqual(out["substitution_audit"][0]["status"],"SUPPORTED_ORDERED_SUBSTITUTION")
        self.assertEqual(out["original_alternative_ids"],("unresolved","a","b"))
        self.assertIsNone(out["selected_alternative_id"])
        self.assertEqual(canonical(out),canonical(pack(r,prior)))
        cap=pack(r,prior,max_substitutions=0)
        self.assertEqual(cap["substitution_status"],"INCOMPLETE")
        self.assertFalse(cap["new_hypotheses"])
    def test_prior_drift(self):
        r=fixture(alt("a",[script("a",0,1)],["a"],{0,1}))
        p=json.loads(canonical(compose(r)))
        p["search_states"]+=1
        with self.assertRaises(ValueError):pack(r,p)
if __name__=="__main__":unittest.main()
