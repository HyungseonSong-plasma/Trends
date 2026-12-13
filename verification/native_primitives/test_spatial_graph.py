"""Synthetic source-bound spatial graph controls; no external PDFs."""
import unittest
from dataclasses import replace

import pymupdf
from reader.pdf_reader import PDFReader
from .test_inventory import char, span, detail
from .spatial_graph import build_verified, verify_graph


def stroke(x0,y0,x1,y1,kind="s",width=.5):
    return {"type":kind,"width":width,"rect":pymupdf.Rect(x0,y0,x1,y1),
            "items":[("l",pymupdf.Point(x0,y0),pymupdf.Point(x1,y1))]}


def relations(graph):
    return {(e.kind,e.source,e.target) for e in graph.edges}


class SpatialGraphTests(unittest.TestCase):
    def test_horizontal_and_isolated(self):
        d=detail([span([char("x",10)]),span([char("+",18)]),
                  span([char("y",80)])])
        g=build_verified(d,[],100,100)
        self.assertEqual(len(g.nodes),3)
        self.assertEqual(relations(g),{("RIGHT_NEAR","r:0","r:1")})
        self.assertEqual(g.nodes[0].refs,((0,0,0,0),))
        self.assertTrue(verify_graph(g,d,[],100,100))

    def test_scripts(self):
        d=detail([span([char("x",10,30)],size=10),
                  span([char("2",16,25)],size=6),
                  span([char("i",16,35)],size=6)])
        g=build_verified(d,[],100,100)
        self.assertIn(("SUPERSCRIPT_HYPOTHESIS","r:0","r:1"),relations(g))
        self.assertIn(("SUBSCRIPT_HYPOTHESIS","r:0","r:2"),relations(g))
        self.assertNotIn(("SUPERSCRIPT_HYPOTHESIS","r:0","r:2"),relations(g))

    def test_competing_parents_preserved(self):
        d=detail([span([char("x",10,30)]),span([char("y",13,30)]),
                  span([char("2",19,25)],size=6)])
        g=build_verified(d,[],100,100)
        self.assertTrue({("SUPERSCRIPT_HYPOTHESIS","r:0","r:2"),
                         ("SUPERSCRIPT_HYPOTHESIS","r:1","r:2")}<=relations(g))

    def test_stroke_and_alternatives(self):
        d=detail([span([char("a",22,25)]),span([char("b",22,44)]),
                  span([char("c",55,25)])])
        drawings=[stroke(20,32,30,32),stroke(19,33,31,33),
                  stroke(40,10,40,25),stroke(20,32,30,32,"f"),
                  stroke(20,32,30,33),stroke(20,32,20,32)]
        g=build_verified(d,drawings,100,100)
        self.assertEqual(g.unsupported_vector_items,4)
        self.assertEqual(relations(g),{("ABOVE_STROKE","r:0","s:0:0"),
            ("BELOW_STROKE","r:1","s:0:0"),("ABOVE_STROKE","r:0","s:1:0"),
            ("BELOW_STROKE","r:1","s:1:0")})
        self.assertEqual(g.nodes[3].refs,((0,0),))

    def test_invalid_and_whitespace_retained_in_inventory_only(self):
        d=detail([span([char("x",10),char(" ",15),
                       char("y",25,b=(25,10,25,12))])])
        g=build_verified(d,[],100,100)
        self.assertEqual(len(g.nodes),1)
        self.assertEqual(g.nodes[0].refs,((0,0,0,0),))

    def test_tamper(self):
        d=detail([span([char("x",10)]),span([char("y",18)])])
        g=build_verified(d,[],100,100)
        with self.assertRaises(ValueError):
            verify_graph(replace(g,edges=()),d,[],100,100)
        with self.assertRaises(ValueError):
            verify_graph(g,detail([span([char("z",10)]),span([char("y",18)])]),[],100,100)
        with self.assertRaises(ValueError):
            verify_graph(g,d,[],101,100)
        with self.assertRaises(ValueError):
            build_verified(d,[],0,100)

    def test_generated_pdf_repeat(self):
        with pymupdf.open() as doc:
            p=doc.new_page(width=100,height=100)
            p.insert_text((20,30),"x",fontsize=10)
            p.insert_text((26,25),"2",fontsize=6)
            p.draw_line((20,40),(35,40),width=.5)
            data=doc.tobytes()
        with pymupdf.open(stream=data,filetype="pdf") as doc:
            p=doc[0]
            g=build_verified(PDFReader._detail(p),p.get_drawings(),100,100)
            self.assertTrue(verify_graph(g,PDFReader._detail(p),p.get_drawings(),100,100))
            self.assertTrue(any(n.kind=="HORIZONTAL_STROKE" for n in g.nodes))
            self.assertTrue(any(n.kind=="SYMBOL_RUN" for n in g.nodes))


if __name__=="__main__":
    unittest.main()
