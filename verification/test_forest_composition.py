import unittest,json
from math_engine.source import SourceRef,canonical
from math_engine.spatial import SpatialGraph
from math_engine.layout import LayoutItem,LayoutSlot,LayoutNode,LayoutAlternative,ParseForest
from math_engine.forest_composition import compose,maximal_disjoint

R=tuple(SourceRef("a"*64,"glyph",str(i)) for i in range(6))
def leaf(i):return LayoutItem(source=R[i])
def node(i):return LayoutItem(node_id=i)
def script(name,a,b,slot="upper"):
    return LayoutNode(name,"SCRIPT_LAYOUT",(LayoutSlot("base",(leaf(a),)),LayoutSlot(slot,(leaf(b),))))
def alt(name,nodes,roots,used):
    return LayoutAlternative(name,tuple(nodes),tuple(node(k) for k in roots),tuple(r for i,r in enumerate(R) if i not in used),("fixture",))
def fixture(*alts):
    g=SpatialGraph("fixture",R,(),())
    f=ParseForest(g.id,R,(alt("unresolved",[],[],set()),*alts))
    return json.loads(canonical({"candidate_id":"fixture","graph":g,"forest":f}))
class CompositionTests(unittest.TestCase):
    def test_disjoint_combination(self):
        r=fixture(alt("a",[script("a",0,1)],["a"],{0,1}),alt("b",[script("b",2,3)],["b"],{2,3}))
        out=compose(r)
        self.assertEqual(len(out["new_alternatives"]),1)
        a=out["new_alternatives"][0]
        self.assertEqual((a["structured_leaves"],a["residual_leaves"]),(4,2))
        self.assertIsNone(out["selected_alternative_id"])
        self.assertEqual(canonical(out),canonical(compose(r)))
    def test_exact_topology_dedup(self):
        r=fixture(alt("a",[script("a",0,1)],["a"],{0,1}),alt("b",[script("b",0,1)],["b"],{0,1}))
        out=compose(r)
        self.assertEqual(len(out["root_hypotheses"]),1)
        self.assertEqual(out["root_hypotheses"][0]["origins"],("a","b"))
        self.assertFalse(out["new_alternatives"])
    def test_subtree_and_partial_overlap(self):
        inner=script("inner",1,2)
        outer=LayoutNode("outer","SCRIPT_LAYOUT",(LayoutSlot("base",(leaf(0),)),LayoutSlot("upper",(node("inner"),))))
        r=fixture(alt("a",[inner],["inner"],{1,2}),alt("b",[inner,outer],["outer"],{0,1,2}),alt("c",[script("c",0,3)],["c"],{0,3}))
        out=compose(r)
        kinds={k for _,_,k in out["pair_audit"]}
        self.assertEqual(kinds,{"EXACT_SUBTREE","PARTIAL_OVERLAP","DISJOINT"})
        self.assertEqual(len(out["new_alternatives"]),1)
        self.assertEqual(out["new_alternatives"][0]["structured_leaves"],4)
    def test_equal_membership_distinct_topology(self):
        r=fixture(alt("a",[script("a",0,1)],["a"],{0,1}),alt("b",[script("b",0,1,"lower")],["b"],{0,1}))
        out=compose(r)
        self.assertEqual(out["pair_audit"][0][2],"EQUAL_LEAVES_DIFFERENT_TOPOLOGY")
        self.assertEqual(len(out["maximal_combinations"]),2)
        self.assertFalse(out["new_alternatives"])
    def test_non_subtree_containment(self):
        inner=script("inner",0,1)
        outer=LayoutNode("outer","SEQUENCE_LAYOUT",(LayoutSlot("items",(leaf(0),leaf(1),leaf(2))),))
        out=compose(fixture(alt("a",[inner],["inner"],{0,1}),alt("b",[outer],["outer"],{0,1,2})))
        self.assertEqual(out["pair_audit"][0][2],"CONTAINMENT_WITHOUT_SUBTREE")
    def test_bounds_and_preservation(self):
        r=fixture(alt("a",[script("a",0,1)],["a"],{0,1}),alt("b",[script("b",2,3)],["b"],{2,3}))
        for kwargs,status in (({"max_roots":1},"ROOT_LIMIT"),({"max_states":1},"STATE_LIMIT"),({"max_solutions":0},"SOLUTION_LIMIT")):
            out=compose(r,**kwargs)
            self.assertEqual(out["search_status"],status)
            self.assertEqual(out["original_alternative_ids"],("unresolved","a","b"))
            self.assertFalse(out["new_alternatives"])
    def test_invalid_source_partition(self):
        r=fixture(alt("a",[script("a",0,1)],["a"],{0,1}))
        r["forest"]["alternatives"][1]["residual"].append(r["forest"]["universe"][0])
        with self.assertRaises(ValueError):compose(r)
if __name__=="__main__":unittest.main()
