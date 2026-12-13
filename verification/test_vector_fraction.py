import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from verification.vector_fraction import drawing_inventory,read_drawings,associate
from verification.vector_fraction_pilot import PLAN
from verification.algorithm_search.math_structure import Feature
from verification.native_structure_graph import build_structure
from verification.native_structure_pilot import PLAN as OLD

class VectorTests(unittest.TestCase):
    def setUp(self):
        self.c=json.loads(PLAN.read_text())["geometry"]

    def test_real_pdf_stroke_rectangle_and_junction(self):
        import pymupdf
        with TemporaryDirectory() as d:
            path=Path(d)/"fixture.pdf"
            with pymupdf.open() as doc:
                p=doc.new_page(width=200,height=200)
                p.draw_line((20,40),(40,40),width=.5)
                p.draw_rect((20,60,40,60.6),color=None,fill=(0,0,0))
                p.draw_line((20,80),(40,80),width=.5)
                p.draw_line((20,70),(20,90),width=.5)
                p.draw_line((20,100),(40,100),width=.5,dashes="[2 2] 0")
                doc.save(path)
            inv=read_drawings(path,1,200,200,"test",self.c)
            self.assertEqual(inv["paths"],5)
            self.assertEqual(inv["counts"]["BAR_HYPOTHESIS"],2)
            self.assertEqual(inv["counts"]["JUNCTION_EXCLUDED"],1)
            self.assertEqual(inv["counts"]["DASHED"],1)
            self.assertEqual({r["source"] for r in inv["bars"] if r["status"]=="BAR_HYPOTHESIS"},{"STROKE_SEGMENT","FILLED_RECTANGLE"})

    def graph(self,boxes):
        gs=[Feature((0,i,0,0),b,(b[0],b[3]),"symbol") for i,b in enumerate(boxes)]
        gm={g.ref:g for g in gs}
        q={"candidate_id":"fixture","bbox_1000":[0,0,1000,1000],"glyph_refs":list(gm)}
        graph=build_structure(q,gm,json.loads(OLD.read_text())["geometry"])
        return graph,gm

    def test_two_sides_and_unambiguous(self):
        graph,gm=self.graph([(22,31,38,39),(22,42,38,50)])
        bar={"id":"bar","bbox":(20,39.75,40,40.25),"status":"BAR_HYPOTHESIS"}
        hs=associate(graph,gm,[bar],200,200,self.c)
        self.assertEqual(len(hs),1)
        self.assertEqual(hs[0]["status"],"HYPOTHESIS")
        self.assertEqual(hs[0]["alternatives"][0]["numerator"]["glyph_refs"],[(0,0,0,0)])
        self.assertEqual(hs[0]["alternatives"][0]["denominator"]["glyph_refs"],[(0,1,0,0)])
        self.assertFalse(associate(graph,gm,[{**bar,"status":"JUNCTION_EXCLUDED"}],200,200,self.c))
        self.assertFalse(associate(graph,gm,[],200,200,self.c))

    def test_one_side_and_ambiguity(self):
        bar={"id":"bar","bbox":(20,39.75,40,40.25),"status":"BAR_HYPOTHESIS"}
        g,gm=self.graph([(22,31,38,39)])
        self.assertFalse(associate(g,gm,[bar],200,200,self.c))
        g,gm=self.graph([(22,27,38,35),(22,31,38,39),(22,42,38,50)])
        hs=associate(g,gm,[bar],200,200,self.c)
        self.assertEqual(hs[0]["status"],"AMBIGUOUS")
        self.assertEqual(len(hs[0]["alternatives"]),2)

if __name__=="__main__":
    unittest.main()
