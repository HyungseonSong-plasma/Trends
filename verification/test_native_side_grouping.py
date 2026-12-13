import unittest
from verification.native_side_grouping import group_side,build
from verification.fraction_hierarchy import leaves
from verification.algorithm_search.math_structure import Feature

C={"margin_height":.25,"gap_height":.65}
def fixture():
    def g(line,i,b,role="symbol"):
        return Feature((0,line,0,i),b,(b[0],b[3]),role)
    gs=[g(0,0,(20,20,25,30)),g(0,1,(25,25,29,31),"digit"),g(1,0,(20,42,28,52)),g(2,0,(20,10,28,15),"bar")]
    gm={g.ref:g for g in gs}
    a,b,c,d=[g.ref for g in gs]
    graph={"candidate_id":"q","runs":[{"id":f"r{i}","glyph_refs":[g.ref]} for i,g in enumerate(gs)],"space_refs":[],"hypotheses":[]}
    bar={"status":"BAR_HYPOTHESIS","bbox":[18,35,32,35.5]}
    h={"id":"h","bar_id":"b","alternatives":[{"numerator":{"glyph_refs":[x]},"denominator":{"glyph_refs":[c]}} for x in (a,b,d)]}
    return gm,graph,bar,h,(a,b,c,d)

class GroupingTests(unittest.TestCase):
    def test_native_line_composite_and_bar_only_exclusion(self):
        gm,graph,bar,h,(a,b,c,d)=fixture()
        out=build(graph,[h],{"b":bar},gm,C)
        row=out["fractions"][0]
        self.assertEqual(row["status"],"COMPOSITE_LAYOUT_HYPOTHESIS")
        self.assertEqual(set(leaves(row["layout"]["numerator"])),{a,b})
        self.assertEqual(leaves(row["layout"]["denominator"]),[c])
        self.assertEqual(out["unassigned_glyph_refs"],[d])
        self.assertEqual(row["sides"]["numerator"]["groups"][1]["excluded_reasons"],["NO_SYMBOL_OR_DIGIT"])

    def test_distinct_lines_ambiguous(self):
        gm,g,b,h,(_,_,_,d)=fixture()
        old=gm[d]
        gm[d]=Feature(d,old.bbox,old.origin,"symbol")
        self.assertIsNone(group_side(h,"numerator",gm,b["bbox"],C)["selected_refs"])

    def test_wrong_side_and_horizontal_gap(self):
        gm,g,b,h,(a,s,c,d)=fixture()
        gm[s]=Feature(s,(25,42,29,48),(25,48),"digit")
        r=group_side(h,"numerator",gm,b["bbox"],C)
        self.assertIn("WRONG_BAR_SIDE",r["groups"][0]["excluded_reasons"])
        gm[s]=Feature(s,(40,20,44,30),(40,30),"digit")
        r=group_side(h,"numerator",gm,[18,35,45,35.5],C)
        self.assertIn("DISCONNECTED_HORIZONTAL_GROUP",r["groups"][0]["excluded_reasons"])

    def test_conflicting_fractions_abstain(self):
        gm,g,b,h,refs=fixture()
        out=build(g,[h,{**h,"id":"h2","bar_id":"c"}],{"b":b,"c":b},gm,C)
        self.assertEqual({r["status"] for r in out["fractions"]},{"FRACTION_OWNERSHIP_CONFLICT"})
        self.assertEqual(set(out["unassigned_glyph_refs"]),set(refs))

    def test_no_fraction_preserves_all(self):
        gm,g,b,h,refs=fixture()
        self.assertEqual(set(build(g,[],{},gm,C)["unassigned_glyph_refs"]),set(refs))

if __name__=="__main__":
    unittest.main()
