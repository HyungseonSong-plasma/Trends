import unittest
from document.equations import Glyph
from verification.operator_components import trace,prefix_verified,start_options,overlap_kind,build
from verification.operator_connection_graph import native_next
from verification.doclaynet_reference.runner import canonical,digest

OPS={"∫":"INTEGRAL","∑":"SUM","√":"SQUARE_ROOT"}
def glyphs(text):
    return [Glyph((0,0,0,i),t,(i*4,10,i*4+4,20),(i*4,20)) for i,t in enumerate(text)]

class ComponentTests(unittest.TestCase):
    def test_omitted_glyph_cannot_bridge(self):
        gs=glyphs("abc")
        gm={g.ref:g for g in gs}
        a,b,c=[g.ref for g in gs]
        full=native_next(gs)
        self.assertEqual(trace(a,full,gm,{a,c},OPS),([a],"WINDOW_OMISSION"))
        self.assertEqual(start_options(a,full,{a,c},set(),[]),([],"NATIVE_SUCCESSOR_OUTSIDE_WINDOW"))

    def test_prefix_adjacency(self):
        gs=glyphs("∫𝑑xf")
        gm={g.ref:g for g in gs}
        a,d,x,f=[g.ref for g in gs]
        e={"refs":[d,x],"following_ref":f}
        self.assertTrue(prefix_verified(a,e,native_next(gs),gm,set(gm)))
        self.assertFalse(prefix_verified(a,e,native_next(gs),gm,{a,d,f}))
        self.assertFalse(prefix_verified(a,{"refs":[x,d],"following_ref":f},native_next(gs),gm,set(gm)))

    def test_explicit_group_and_boundaries(self):
        for text,reason,n in (("(a[b])x","BALANCED_INITIAL_GROUP",6),("x∫y","NEXT_LARGE_OPERATOR",1),("x=y","EXPLICIT_SEPARATOR",1),("x,","EXPLICIT_SEPARATOR",1),("(x]","UNMATCHED_DELIMITER",2),("xy","NATIVE_LINE_END",2)):
            gs=glyphs(text)
            gm={g.ref:g for g in gs}
            seq,actual=trace(gs[0].ref,native_next(gs),gm,set(gm),OPS)
            self.assertEqual((actual,len(seq)),(reason,n))

    def test_horizontal_ties_not_resolved(self):
        gs=glyphs("∑xy")
        a,x,y=[g.ref for g in gs]
        es=[{"kind":"NEAREST_HORIZONTAL","source":a,"target":q} for q in (x,y)]
        opts,route=start_options(a,{},set((a,x,y)),set(),es)
        self.assertEqual(route,"HORIZONTAL")
        self.assertEqual(len(opts),2)

    def test_overlap_not_nesting(self):
        self.assertEqual(overlap_kind({1},{1,2}),"STRICT_SUBSET")
        self.assertEqual(overlap_kind({1,2},{2,3}),"PARTIAL_OVERLAP")
        self.assertEqual(overlap_kind({1},{1}),"EQUAL")
        self.assertEqual(overlap_kind({1},{2}),"DISJOINT")

    def test_integral_fragment_is_not_complete_scope(self):
        gs=glyphs("∫𝑑xf")
        gm={g.ref:g for g in gs}
        a,d,x,f=[g.ref for g in gs]
        graph={"candidate_id":"q","source_glyph_count":4,"source_glyph_sha256":digest(canonical(sorted(gm)))}
        p={"operator_ref":a,"status":"NO_SCOPE_EVIDENCE","scope_options":[]}
        o={"operator_ref":a,"family":"INTEGRAL","limits":{}}
        record={"window":{"graph":graph,"analysis":{"operators":[o]}},"scope":{"operators":[p]}}
        connection={"candidate_id":"q","anchor_ref":a,"source_graph_sha256":digest(canonical(graph)),
                    "nodes":[{"ref":r} for r in gm],"edges":[],
                    "operators":[{"operator_ref":a,"family":"INTEGRAL","prior_scope_sha256":digest(canonical(p)),
                    "differential_evidence":[{"kind":"PREFIX_DIFFERENTIAL_EVIDENCE","refs":[d,x],"following_ref":f}]}]}
        result=build(connection,record,gm,OPS)
        self.assertEqual(result["operators"][0]["scope_status"],"BOUNDED_FRAGMENT_ONLY")
        self.assertEqual(result["operators"][0]["operand_fragments"][0]["glyph_refs"],[f])
        self.assertEqual(set(result["source_glyph_refs"]),set(gm))
        self.assertEqual(canonical(result),canonical(build(connection,record,gm,OPS)))

if __name__=="__main__":
    unittest.main()
