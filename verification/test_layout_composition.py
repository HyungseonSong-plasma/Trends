import unittest
from verification.layout_composition import region,compose,relation,from_graph
from verification.doclaynet_reference.runner import canonical,digest

def g(i):
    return (0,0,0,i)

class CompositionTests(unittest.TestCase):
    def setUp(self):
        self.u={g(i) for i in range(6)}
    def r(self,kind,slots):
        return region(kind,{k:[g(i) for i in v] for k,v in slots.items()},kind,self.u)
    def test_nested_script_inside_fraction(self):
        f=self.r("FRACTION",{"numerator":[0,1,2],"denominator":[3]})
        s=self.r("SUBSCRIPT",{"base":[0],"script":[1]})
        out=compose(self.u,[f,s],[])
        self.assertEqual(out["parent_edges"],[{"child":s["id"],"parent":f["id"],"slot":"numerator"}])
        self.assertEqual(out["residual_glyph_refs"],[g(4),g(5)])
        self.assertEqual(len(out["forest"]),1)
    def test_cross_slot_and_partial_overlap(self):
        f=self.r("FRACTION",{"numerator":[0,1],"denominator":[2,3]})
        s=self.r("SCRIPT",{"base":[1],"script":[2]})
        p=self.r("OTHER",{"body":[3,4]})
        self.assertEqual(relation(f,s),"CROSS_SLOT")
        self.assertEqual(relation(f,p),"PARTIAL_OVERLAP")
        out=compose(self.u,[f,s,p],[])
        self.assertEqual(len(out["unresolved_region_ids"]),3)
        self.assertEqual(out["residual_glyph_refs"],sorted(self.u))
    def test_equal_membership_conflict(self):
        a=self.r("A",{"base":[0],"script":[1]})
        b=self.r("B",{"body":[0,1]})
        out=compose(self.u,[a,b],[])
        self.assertEqual(out["conflicts"][0]["kind"],"EQUAL_MEMBERSHIP")
        self.assertFalse(out["forest"])
    def test_surviving_child_after_conflict(self):
        a=self.r("A",{"body":[0,1,2]})
        b=self.r("B",{"body":[2,3]})
        c=self.r("C",{"body":[0,1]})
        out=compose(self.u,[a,b,c],[])
        self.assertEqual(out["forest"][0]["region_id"],c["id"])
        self.assertFalse(out["parent_edges"])
    def test_evidence_only_and_linkage(self):
        graph={"candidate_id":"x","runs":[{"id":"r","glyph_refs":sorted(self.u)}],"space_refs":[],"source_glyph_count":6,
               "source_glyph_sha256":digest(canonical(sorted(self.u))),"hypotheses":[{"id":"d","kind":"DELIMITER_ORDER","status":"TYPE_UNVERIFIED"}]}
        out=from_graph(graph)
        self.assertEqual(len(out["evidence_only"]),1)
        self.assertEqual(out["residual_glyph_refs"],sorted(self.u))
        self.assertEqual(canonical(out),canonical(from_graph(graph)))
        with self.assertRaises(ValueError):
            from_graph(graph,{"candidate_id":"wrong","prior_graph_sha256":"bad"})
    def test_invalid_membership(self):
        with self.assertRaises(ValueError):
            self.r("INVALID",{"a":[0,1],"b":[1,2]})
        with self.assertRaises(ValueError):
            self.r("INVALID",{"a":[9]})

if __name__=="__main__":
    unittest.main()
