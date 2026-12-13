import unittest
from verification.layout_composition import compose,region
from verification.script_composition import normalize,replay
from verification.doclaynet_reference.runner import canonical

def g(i):return (0,0,0,i)
class ScriptCompositionTests(unittest.TestCase):
    def setUp(self):self.u={g(i) for i in range(8)}
    def r(self,k,slots,p=None):return region(k,{s:[g(i) for i in v] for s,v in slots.items()},p or k,self.u)
    def pair(self):return [self.r("SUPERSCRIPT",{"base":[0],"script":[1]}),self.r("SUBSCRIPT",{"base":[0],"script":[2]})]
    def test_merge_and_recover(self):
        a,b=self.pair()
        old={"candidate_id":"q","source_graph_sha256":"fixture",**compose(self.u,[a,b],[])}
        out=replay(old)
        self.assertEqual(len(out["regions"]),1)
        self.assertEqual(out["regions"][0]["kind"],"SCRIPT_LAYOUT")
        self.assertEqual(set(out["recovered_original_ids"]),{a["id"],b["id"]})
        self.assertFalse(out["lost_original_ids"])
        self.assertEqual(out["residual_glyph_refs"],[g(i) for i in range(3,8)])
        self.assertEqual(canonical(out),canonical(replay(old)))
    def test_nested_fraction(self):
        a,b=self.pair()
        f=self.r("FRACTION_LAYOUT",{"numerator":[0,1,2,3],"denominator":[4]})
        old={"candidate_id":"q","source_graph_sha256":"fixture",**compose(self.u,[a,b,f],[])}
        out=replay(old)
        self.assertEqual(len(out["parent_edges"]),1)
        self.assertEqual(out["parent_edges"][0]["slot"],"numerator")
        self.assertEqual(len(out["represented_original_ids"]),3)
    def test_competing_upper(self):
        a,b=self.pair()
        c=self.r("SUPERSCRIPT",{"base":[0],"script":[3]},"other")
        out,links,abstain=normalize(self.u,[a,b,c])
        self.assertEqual(len(out),3)
        self.assertFalse(links)
        self.assertEqual(abstain[0]["reason"],"COMPETING_SCRIPT_REGIONS")
    def test_overlap_and_distinct_base(self):
        a,b=self.pair()
        c=self.r("SUBSCRIPT",{"base":[0],"script":[1]})
        self.assertEqual(normalize(self.u,[a,c])[2][0]["reason"],"SHARED_SCRIPT_GLYPHS")
        d=self.r("SUBSCRIPT",{"base":[3],"script":[2]})
        self.assertFalse(normalize(self.u,[a,d])[1])
    def test_replay_guard(self):
        old={"candidate_id":"q","source_graph_sha256":"fixture",**compose(self.u,self.pair(),[])}
        old["residual_glyph_refs"].pop()
        with self.assertRaises(ValueError):replay(old)

if __name__=="__main__":unittest.main()
