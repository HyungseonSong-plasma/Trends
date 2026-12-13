import unittest
import json
from document.equations import Glyph
from verification.operator_layout import identity,analyze,window
from verification.operator_layout_pilot import PLAN
from verification.native_structure_pilot import PLAN as STRUCTURE
from verification.native_structure_graph import build_structure
from verification.algorithm_search.math_structure import features

class OperatorTests(unittest.TestCase):
    def setUp(self):
        p=json.loads(PLAN.read_text())
        self.ops=p["operators"]
        self.c=p["geometry"]
        self.sc=json.loads(STRUCTURE.read_text())["geometry"]
    def g(self,i,text,box,line=0):
        return Glyph((0,line,0,i),text,box,(box[0],box[3]))
    def analyze(self,gs):
        gm={g.ref:g for g in gs}
        graph=build_structure({"candidate_id":"q","bbox_1000":[0,0,1000,1000],"glyph_refs":list(gm)},
                              {g.ref:g for g in features(gs)},self.sc)
        return analyze(graph,gm,self.ops,self.c)["operators"]
    def test_exact_codepoints(self):
        self.assertEqual(identity("∑",self.ops),"SUM")
        self.assertEqual(identity("∫",self.ops),"INTEGRAL")
        self.assertEqual(identity("√",self.ops),"SQUARE_ROOT")
        for t in ("Σ","S","∑x","\ufffd",""):
            self.assertIsNone(identity(t,self.ops))
    def test_bounds_and_missing(self):
        op=self.g(0,"∑",(20,20,30,40))
        a=self.g(1,"N",(24,10,29,16),1)
        b=self.g(2,"1",(24,42,29,48),2)
        out=self.analyze([op,a,b])[0]
        self.assertEqual(out["limits"]["upper"]["options"][0]["glyph_refs"],[a.ref])
        self.assertEqual(out["limits"]["lower"]["options"][0]["glyph_refs"],[b.ref])
        self.assertEqual(self.analyze([op])[0]["limits"]["lower"]["status"],"NO_EVIDENCE")
        self.assertEqual(out["operand_scope"],"NOT_EVALUATED")
    def test_ambiguous_upper_groups(self):
        op=self.g(0,"∫",(20,20,30,40))
        a=self.g(1,"N",(24,10,29,16),1)
        b=self.g(2,"2",(24,17,29,23),2)
        out=self.analyze([op,a,b])[0]
        self.assertEqual(out["limits"]["upper"]["status"],"AMBIGUOUS")
    def test_root_not_claimed_as_radicand(self):
        op=self.g(0,"√",(20,20,30,40))
        a=self.g(1,"x",(30,26,35,36))
        b=self.g(2,"y",(80,26,85,36))
        r=self.analyze([op,a,b])[0]
        self.assertEqual(r["right_neighbor"]["glyph_refs"],[a.ref])
        self.assertEqual(r["right_neighbor"]["radicand_extent"],"NOT_EVALUATED")
    def test_window_anchor_and_conservation(self):
        op=self.g(0,"∏",(20,20,30,40))
        a=self.g(1,"x",(33,26,38,36))
        gm={g.ref:g for g in (op,a)}
        r=window(op,gm,"page",100,100,self.ops,self.c,self.sc)
        self.assertEqual(r["anchor_ref"],op.ref)
        self.assertEqual(r["analysis"]["source_glyph_count"],2)
        self.assertEqual(r["analysis"]["operators"][0]["operator_kind"],"PRODUCT")
        self.assertEqual(r,window(op,gm,"page",100,100,self.ops,self.c,self.sc))

if __name__=="__main__":
    unittest.main()
