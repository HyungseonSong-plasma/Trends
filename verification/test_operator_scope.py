import unittest
from document.equations import Glyph
from verification.operator_scope import delimiter_group,integral_groups,root_groups,analyze_scope
from verification.doclaynet_reference.runner import canonical,digest

OPS={"∫":"INTEGRAL","∑":"SUM","√":"SQUARE_ROOT"}
C={"baseline_ratio":.65,"max_gap_height":.8,"overbar_join_height":.6,"overbar_start_height":.5,"overbar_max_gap_height":.55,"overbar_min_cover":.85}
def g(i,t,x,y=20,w=5,h=10):
    return Glyph((0,0,0,i),t,(x,y,x+w,y+h),(x,y+h))

class ScopeTests(unittest.TestCase):
    def test_typed_nested_delimiters(self):
        gs=[g(i,t,10+i*5) for i,t in enumerate("([x])")]
        self.assertEqual(delimiter_group(gs),[gs])
        wrong=[g(i,t,10+i*5) for i,t in enumerate("([x)]")]
        self.assertFalse(delimiter_group(wrong))
        self.assertFalse(delimiter_group(gs[:-1]))
        self.assertFalse(delimiter_group([g(0,"x",10)]))
    def test_integral_differential_and_ambiguity(self):
        gs=[g(i,t,10+i*5) for i,t in enumerate("xdx")]
        self.assertEqual(integral_groups(gs,OPS)[0]["body_refs"],[gs[0].ref])
        self.assertEqual(integral_groups(gs,OPS)[0]["differential_refs"],[gs[1].ref,gs[2].ref])
        self.assertEqual(len(integral_groups([g(i,t,10+i*5) for i,t in enumerate("xdxdy")],OPS)),2)
        self.assertFalse(integral_groups([g(i,t,10+i*5) for i,t in enumerate("x=dx")],OPS))
        self.assertFalse(integral_groups([g(i,t,10+i*5) for i,t in enumerate("x∫dx")],OPS))
    def test_root_overbar_only(self):
        op=g(0,"√",10,10,10,20)
        gs=[g(1,"x",20,20),g(2,"y",25,20)]
        bar={"id":"a","bbox":[20,10,30,10.5],"status":"BAR_HYPOTHESIS"}
        self.assertEqual(root_groups(op,gs,[bar],C)[0]["scope_refs"],[x.ref for x in gs])
        self.assertFalse(root_groups(op,gs,[],C))
        self.assertFalse(root_groups(op,gs,[{**bar,"status":"JUNCTION_EXCLUDED"}],C))
        self.assertEqual(len(root_groups(op,gs,[bar,{**bar,"id":"b"}],C)),2)
    def test_ownership_and_conservation(self):
        op=g(0,"∑",10,10,10,20)
        gs=[op]+[g(i,t,15+i*5) for i,t in enumerate("(x)",1)]
        gm={x.ref:x for x in gs}
        graph={"candidate_id":"fixture","runs":[{"id":"r","glyph_refs":list(gm)}],"space_refs":[],"source_glyph_count":4,"hypotheses":[]}
        prior={"operator_ref":op.ref,"operator_kind":"SUM","family":"SUM","limits":{}}
        win={"anchor_ref":op.ref,"graph":graph,"analysis":{"operators":[prior]}}
        out=analyze_scope(win,gm,[],OPS,C)
        self.assertEqual(out["operators"][0]["status"],"SCOPE_HYPOTHESIS")
        self.assertEqual(out["unassigned_glyph_refs"],[])
        self.assertEqual(canonical(out),canonical(analyze_scope(win,gm,[],OPS,C)))
        win["analysis"]["operators"]=[prior,prior]
        out=analyze_scope(win,gm,[],OPS,C)
        self.assertEqual({o["status"] for o in out["operators"]},{"CROSS_OPERATOR_OWNERSHIP_CONFLICT"})
        self.assertEqual(set(out["unassigned_glyph_refs"]),set(gm))

if __name__=="__main__":
    unittest.main()
