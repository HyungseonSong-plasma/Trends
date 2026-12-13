import unittest
from verification.fraction_hierarchy import choose,expand,layout,leaves,build
from verification.algorithm_search.math_structure import Feature

C={"margin_height":.25,"dominance_margin":.15}

def fixture():
    def g(i,b):
        return Feature((0,0,0,i),b,(b[0],b[3]),"symbol")
    gs=[g(0,(20,20,30,30)),g(1,(30,16,34,21)),g(2,(20,42,30,52)),g(3,(30,43,34,48))]
    m={g.ref:g for g in gs}
    a,b,c,d=[g.ref for g in gs]
    graph={"candidate_id":"q","runs":[{"id":f"r{i}","glyph_refs":[g.ref]} for i,g in enumerate(gs)],"space_refs":[],
           "hypotheses":[{"id":"s1","kind":"SCRIPT","status":"HYPOTHESIS","alternatives":[{"base_glyph_ref":a,"base_run":"r0","script_run":"r1","kind":"SUPERSCRIPT"}]}]}
    bars={"b":{"status":"BAR_HYPOTHESIS","bbox":[18,35,36,35.5]}}
    h={"id":"h","bar_id":"b","alternatives":[{"numerator":{"glyph_refs":[a]},"denominator":{"glyph_refs":[c]}}]}
    return m,graph,bars,h,(a,b,c,d)

class HierarchyTests(unittest.TestCase):
    def test_dominance_and_tradeoff(self):
        a={"metrics":[.3,.1,.2]}
        b={"metrics":[.5,.2,.4]}
        self.assertIs(choose([a,b],.15),a)
        self.assertIsNone(choose([a,{"metrics":[.2,.3,.3]}],.15))
        self.assertIsNone(choose([a,dict(a)],.15))

    def test_script_closure_and_fraction_tree(self):
        m,g,b,h,(a,s,d,e)=fixture()
        r=build(g,[h],b,m,C)
        f=r["fractions"][0]
        self.assertEqual(f["status"],"PREFERRED_LAYOUT_HYPOTHESIS")
        self.assertEqual(set(leaves(f["layout"]["numerator"])),{a,s})
        self.assertEqual(leaves(f["layout"]["denominator"]),[d])
        self.assertEqual(r["unassigned_glyph_refs"],[e])

    def test_cross_bar_and_ownership_conflict(self):
        m,g,b,h,(a,s,d,e)=fixture()
        refs,ids=expand({a},[{"base":a,"members":{d},"id":"bad"}],m,b["b"]["bbox"],"numerator",.25)
        self.assertEqual(refs,{a})
        self.assertEqual(ids,[])
        self.assertIsNone(layout({a,s,d},[{"base":a,"members":{s},"kind":"SUPERSCRIPT","id":"1"},{"base":d,"members":{s},"kind":"SUPERSCRIPT","id":"2"}],m))

    def test_competing_fractions_abstain(self):
        m,g,b,h,refs=fixture()
        b["c"]=dict(b["b"])
        r=build(g,[h,{**h,"id":"h2","bar_id":"c"}],b,m,C)
        self.assertEqual({f["status"] for f in r["fractions"]},{"FRACTION_OWNERSHIP_CONFLICT"})
        self.assertEqual(set(r["unassigned_glyph_refs"]),set(refs))

    def test_empty_hypotheses_preserve_all(self):
        m,g,b,h,refs=fixture()
        r=build(g,[],b,m,C)
        self.assertEqual(set(r["unassigned_glyph_refs"]),set(refs))

if __name__=="__main__":
    unittest.main()
