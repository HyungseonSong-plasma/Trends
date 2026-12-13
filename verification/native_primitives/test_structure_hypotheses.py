"""Synthetic source membership and alternative structure fixtures."""
import unittest
from dataclasses import replace
from .test_inventory import char, span, detail
from .test_spatial_graph import stroke
from .structure_hypotheses import build_structure, verify_structure, compose


class StructureHypothesisTests(unittest.TestCase):
    def test_dual_scripts_keep_single_alternatives(self):
        d=detail([span([char("x",10,30)],size=10),
                  span([char("2",16,25)],size=6),
                  span([char("i",16,35)],size=6)])
        g,s=build_structure(d,[],100,100)
        dual=[h for h in s.hypotheses if h.kind=="DUAL_SCRIPT"]
        self.assertEqual(len(dual),1)
        self.assertEqual(dict(dual[0].roles),{"base":"r:0","superscript":"r:1","subscript":"r:2"})
        self.assertEqual(len(dual[0].primitive_refs),3)
        self.assertEqual(sum(h.kind=="SCRIPT" for h in s.hypotheses),2)
        self.assertEqual(len(dict(s.shared_node_index)["r:0"]),3)
        self.assertTrue(verify_structure(s,g,d,[],100,100))

    def test_competing_parents(self):
        d=detail([span([char("x",10,30)]),span([char("y",13,30)]),
                  span([char("2",19,25)],size=6)])
        _,s=build_structure(d,[],100,100)
        scripts=[h for h in s.hypotheses if h.kind=="SCRIPT"]
        self.assertEqual({dict(h.roles)["base"] for h in scripts if dict(h.roles).get("superscript")=="r:2"},{"r:0","r:1"})
        self.assertEqual(len(dict(s.shared_node_index)["r:2"]),2)

    def test_fraction_alternatives_and_unused(self):
        d=detail([span([char("a",22,25)]),span([char("b",22,44)]),
                  span([char("c",55,25)])])
        drawings=[stroke(20,32,30,32),stroke(19,33,31,33)]
        g,s=build_structure(d,drawings,100,100)
        fractions=[h for h in s.hypotheses if h.kind=="FRACTION"]
        self.assertEqual(len(fractions),2)
        self.assertEqual({dict(h.roles)["bar"] for h in fractions},{"s:0:0","s:1:0"})
        self.assertEqual(len(dict(s.shared_node_index)["r:0"]),2)
        self.assertIn("r:2",s.unused_nodes)
        for h in fractions:
            self.assertEqual(len(h.primitive_refs),3)
            self.assertEqual(len(h.supporting_edges),2)
            self.assertTrue(any(k=="HORIZONTAL_STROKE" for k,r in h.primitive_refs))
        self.assertTrue(verify_structure(s,g,d,drawings,100,100))
        self.assertEqual((g,s),build_structure(d,drawings,100,100))

    def test_no_fraction_for_one_sided_or_invalid_strokes(self):
        d=detail([span([char("a",22,25)])])
        _,s=build_structure(d,[stroke(20,32,30,32)],100,100)
        self.assertFalse(s.hypotheses)
        d=detail([span([char("a",22,25)]),span([char("b",22,44)])])
        _,s=build_structure(d,[stroke(20,32,30,32,"f"),stroke(20,32,20,44)],100,100)
        self.assertFalse(s.hypotheses)

    def test_tampered_membership_and_input(self):
        d=detail([span([char("x",10,30)],size=10),span([char("2",16,25)],size=6)])
        g,s=build_structure(d,[],100,100)
        h=s.hypotheses[0]
        invalid=replace(s,hypotheses=(replace(h,primitive_refs=()),))
        with self.assertRaises(ValueError):
            verify_structure(invalid,g,d,[],100,100)
        with self.assertRaises(ValueError):
            verify_structure(s,replace(g,edges=()),d,[],100,100)
        with self.assertRaises(ValueError):
            compose(replace(g,edges=g.edges+g.edges))

    def test_same_page_members_not_reassigned(self):
        d=detail([span([char("a",22,25)]),span([char("b",22,44)])])
        g,s=build_structure(d,[stroke(20,32,30,32)],100,100)
        before=g
        self.assertEqual(s,compose(g))
        self.assertEqual(g,before)
        self.assertEqual(len(g.nodes),3)


if __name__=="__main__":
    unittest.main()
