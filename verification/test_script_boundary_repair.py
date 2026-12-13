import unittest
from document.equations import Glyph
from verification.layout_composition import region,compose
from verification.script_boundary_repair import split_slot,anchors,repair
from verification.doclaynet_reference.runner import canonical

C={"gap_height":.65,"size_ratio":.78,"min_shift":.18,"max_shift":.9,"min_gap":-.4,"max_gap":.4}
def g(i,text,x,y,w=5,h=10,line=0):
    return Glyph((0,line,0,i),text,(x,y,x+w,y+h),(x,y+h))

class BoundaryTests(unittest.TestCase):
    def fixture(self):
        a=g(0,"n",10,10)
        e=g(1,"e",15,17,3,6)
        b=g(2,"T",40,10)
        i=g(3,"i",45,17,3,6)
        d=g(4,"z",40,35)
        gm={x.ref:x for x in (a,e,b,i,d)}
        u=set(gm)
        bad=region("SUBSCRIPT",{"base":[a.ref],"script":[e.ref,i.ref]},"bad",u)
        frac=region("FRACTION_LAYOUT",{"numerator":[b.ref,i.ref],"denominator":[d.ref]},"frac",u)
        old={"candidate_id":"q",**compose(u,[bad,frac],[])}
        return a,e,b,i,d,gm,old
    def test_split_and_local_nesting(self):
        a,e,b,i,d,gm,old=self.fixture()
        self.assertEqual(split_slot([e.ref,i.ref],gm,C),[[e.ref],[i.ref]])
        out=repair(old,gm,C)
        self.assertFalse(out["rollback"])
        self.assertEqual(len(out["newly_retained_prior_ids"]),1)
        self.assertEqual(len(out["retained_rebuilt_ids"]),2)
        self.assertEqual(len(out["parent_edges"]),1)
        self.assertEqual(out["parent_edges"][0]["slot"],"numerator")
        self.assertEqual(canonical(out),canonical(repair(old,gm,C)))
    def test_root_not_generic_base(self):
        root=g(0,"√",10,10)
        x=g(1,"x",15,17,3,6)
        gm={a.ref:a for a in (root,x)}
        self.assertEqual(anchors([x.ref],"SUBSCRIPT",gm,C),[])
    def test_ambiguity_and_wrong_direction(self):
        a=g(0,"n",10,10)
        b=g(1,"m",10,10)
        e=g(2,"e",15,17,3,6)
        gm={x.ref:x for x in (a,b,e)}
        self.assertEqual(anchors([e.ref],"SUBSCRIPT",gm,C),[a.ref,b.ref])
        self.assertFalse(anchors([e.ref],"SUPERSCRIPT",gm,C))
    def test_preexisting_region_loss_guard(self):
        a,e,b,i,d,gm,old=self.fixture()
        z=g(5,"z",90,60)
        gm[z.ref]=z
        u=set(gm)
        # Original bad script conflicts with other only through i. The
        # retained region owns b and d, and the rebuilt b_i crosses it.
        bad=region("SUBSCRIPT",{"base":[a.ref],"script":[e.ref,i.ref]},"bad",u)
        competing=region("OTHER",{"body":[i.ref,z.ref]},"competing",u)
        preserved=region("OTHER",{"body":[b.ref,d.ref]},"preserved",u)
        prior={"candidate_id":"q",**compose(u,[bad,competing,preserved],[])}
        out=repair(prior,gm,C)
        self.assertTrue(out["rollback"])
        self.assertIn(preserved["id"],out["attempted_lost_ids"])
        self.assertEqual(out["forest"],prior["forest"])
        prior["residual_glyph_refs"].pop()
        with self.assertRaises(ValueError):
            repair(prior,gm,C)
    def test_no_conflict_unchanged(self):
        a,e,b,i,d,gm,old=self.fixture()
        prior={"candidate_id":"q",**compose(set(gm),[],[])}
        out=repair(prior,{},C)
        self.assertFalse(out["repairs"])
        self.assertEqual(out["residual_glyph_refs"],prior["residual_glyph_refs"])

if __name__=="__main__":unittest.main()
