import unittest
from document.equations import Glyph
from verification.operator_connection_graph import differential_marker,native_next,horizontal,differential_options,build
from verification.doclaynet_reference.runner import canonical,digest

C={"baseline_ratio":.25,"gap_height":.65,"tie_tolerance":.05}
OPS={"∫":"INTEGRAL","∑":"SUM","√":"SQUARE_ROOT"}
def g(i,t,x,y=10,line=0):
    return Glyph((0,line,0,i),t,(x,y,x+4,y+10),(x,y+10))

class ConnectionTests(unittest.TestCase):
    def test_exact_styled_d(self):
        self.assertTrue(differential_marker("𝑑"))
        self.assertTrue(differential_marker("d"))
        for t in ("D","𝛿","∂","ⅆ","dd",""):
            self.assertFalse(differential_marker(t))
    def test_prefix_and_suffix_differential(self):
        gs=[g(i,t,i*4) for i,t in enumerate("∫𝑑xf")]
        gm={a.ref:a for a in gs}
        out=differential_options(gs[0],native_next(gs),gm,[a.ref for a in gs[1:]],OPS)
        self.assertEqual([a["kind"] for a in out],["PREFIX_DIFFERENTIAL_EVIDENCE"])
        gs=[g(i,t,i*4) for i,t in enumerate("∫f𝑑x")]
        gm={a.ref:a for a in gs}
        out=differential_options(gs[0],native_next(gs),gm,[a.ref for a in gs[1:]],OPS)
        self.assertEqual([a["kind"] for a in out],["SUFFIX_DIFFERENTIAL_EVIDENCE"])
    def test_missing_prefix_body(self):
        gs=[g(i,t,i*4) for i,t in enumerate("∫dx")]
        self.assertFalse(differential_options(gs[0],native_next(gs),{a.ref:a for a in gs},[a.ref for a in gs[1:]],OPS))
    def test_horizontal_ties_and_long_gap(self):
        a=g(0,"a",0)
        b=g(1,"b",5)
        z=g(0,"c",5,line=1)
        far=g(3,"x",100)
        self.assertEqual(set(horizontal([a,b,z,far],C)),{(a.ref,b.ref),(a.ref,z.ref)})
    def test_graph_source_and_prior_scope_preserved(self):
        gs=[g(i,t,i*4) for i,t in enumerate("∑xy")]
        gm={a.ref:a for a in gs}
        graph={"candidate_id":"q","runs":[{"id":"r","glyph_refs":list(gm)}],"space_refs":[],
            "source_glyph_count":3,"source_glyph_sha256":digest(canonical(sorted(gm))),"hypotheses":[]}
        o={"id":"o","operator_ref":gs[0].ref,"family":"SUM","limits":{}}
        p={"operator_ref":gs[0].ref,"status":"SCOPE_HYPOTHESIS","scope_options":[{"scope_refs":[gs[1].ref,gs[2].ref]}],"right_run_refs":[gs[1].ref,gs[2].ref]}
        record={"window":{"graph":graph,"anchor_ref":gs[0].ref,"analysis":{"operators":[o]}},"scope":{"operators":[p]}}
        r=build(record,gm,[],OPS,C,{})
        self.assertEqual(r["operators"][0]["diagnosis"],"PRIOR_SCOPE_RETAINED")
        self.assertEqual({tuple(n["ref"]) for n in r["nodes"]},set(gm))
        self.assertEqual(sum(e["kind"]=="PRIOR_SCOPE" for e in r["edges"]),2)
        self.assertEqual(canonical(r),canonical(build(record,gm,[],OPS,C,{})))

if __name__=="__main__":
    unittest.main()
