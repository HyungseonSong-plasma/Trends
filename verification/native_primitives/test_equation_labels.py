"""Synthetic equation label fixtures; lexical recognition is not semantic truth."""
import unittest
from dataclasses import replace
from .test_inventory import char, span, detail
from .test_spatial_graph import stroke
from .equation_labels import build_labels, verify_labels


def run(value,x,y=30,size=10):
    return span([char(c,x+5*i,y) for i,c in enumerate(value)],size=size)


class EquationLabelTests(unittest.TestCase):
    def test_same_line_and_ambiguous_body_anchors(self):
        d=detail([run("x=1",10),run("+y",35),run("(12a)",80)])
        g,s,l=build_labels(d,[],150,100)
        self.assertEqual(len(l.labels),1)
        label=l.labels[0]
        self.assertEqual(label.text,"(12a)")
        self.assertEqual(label.glyph_refs,tuple((0,0,2,i) for i in range(5)))
        self.assertTrue(label.rightmost_native_line)
        self.assertEqual({a.anchor_id for a in l.attachments},{"r:0","r:1"})
        self.assertEqual(len(g.nodes),3)
        self.assertTrue(verify_labels(l,g,s,d,[],150,100))

    def test_detached_label_and_split_spans(self):
        d={"blocks":[{"lines":[{"dir":(1,0),"wmode":0,"spans":[run("x=1",10)]}]},
                     {"lines":[{"dir":(1,0),"wmode":0,"spans":[run("(",80),run("12",85),run(")",95)]}]}]}
        g,s,l=build_labels(d,[],150,100)
        self.assertEqual(len(l.labels),1)
        label=l.labels[0]
        self.assertEqual(label.text,"(12)")
        self.assertEqual(label.native_line,(1,0))
        self.assertEqual(len(label.node_ids),3)
        self.assertEqual(len(label.supporting_edges),2)
        self.assertEqual(len(l.attachments),1)
        self.assertEqual(l.attachments[0].anchor_id,"r:0")
        self.assertTrue(verify_labels(l,g,s,d,[],150,100))

    def test_lexical_variants_and_negative_patterns(self):
        for value in ("(1)","(12a)","(A.3)","(2.4b)","(3-2)"):
            with self.subTest(value=value):
                _,_,l=build_labels(detail([run(value,20)]),[],150,100)
                self.assertEqual([x.text for x in l.labels],[value])
                self.assertFalse(l.attachments)
        for value in ("(x)","(1+2)","(1,2)","(1ab)","[1]","(１)","()","(1"):
            with self.subTest(value=value):
                _,_,l=build_labels(detail([run(value,20)]),[],150,100)
                self.assertFalse(l.labels)

    def test_inline_reference_retained_not_attached(self):
        d=detail([run("See",10),run("(1)",35),run("above",60)])
        g,s,l=build_labels(d,[],150,100)
        self.assertEqual(len(l.labels),1)
        self.assertEqual(l.labels[0].wordlike_run_count,2)
        self.assertFalse(l.labels[0].rightmost_native_line)
        self.assertFalse(l.attachments)
        self.assertEqual(len(g.nodes),3)

    def test_parenthesized_operand_not_removed(self):
        d=detail([run("x=",10),run("(1)",21)])
        g,s,l=build_labels(d,[],150,100)
        self.assertEqual(len(l.labels),1)
        self.assertFalse(l.attachments)
        self.assertEqual(len(g.nodes),2)
        self.assertEqual(l.labels[0].neighboring_nodes,("r:0",))

    def test_structure_anchor(self):
        d=detail([run("a",22,25),run("b",22,44),run("(3)",80,35)])
        g,s,l=build_labels(d,[stroke(20,32,30,32)],150,100)
        fractions=[h.id for h in s.hypotheses if h.kind=="FRACTION"]
        self.assertEqual(len(fractions),1)
        self.assertIn(("STRUCTURE",fractions[0]),{(a.anchor_kind,a.anchor_id) for a in l.attachments})

    def test_wrong_vertical_and_missing_body(self):
        for spans in ([run("x=1",10,15),run("(2)",80,65)],[run("word",10),run("(2)",80)]):
            _,_,l=build_labels(detail(spans),[],150,100)
            self.assertEqual(len(l.labels),1)
            self.assertFalse(l.attachments)

    def test_source_tamper_and_reproducibility(self):
        d=detail([run("x=1",10),run("(12)",80)])
        g,s,l=build_labels(d,[],150,100)
        self.assertEqual((g,s,l),build_labels(d,[],150,100))
        for bad in (replace(l,labels=()),replace(l,attachments=()),
                    replace(l,labels=(replace(l.labels[0],glyph_refs=()),))):
            with self.assertRaises(ValueError):
                verify_labels(bad,g,s,d,[],150,100)
        with self.assertRaises(ValueError):
            verify_labels(l,g,s,detail([run("x=2",10),run("(12)",80)]),[],150,100)

    def test_no_labels_empty_and_plain(self):
        for d in (detail([]),detail([run("ordinary",10)])):
            _,_,l=build_labels(d,[],150,100)
            self.assertFalse(l.labels)
            self.assertFalse(l.attachments)


if __name__=="__main__":
    unittest.main()
