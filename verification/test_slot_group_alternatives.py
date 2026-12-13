import json,unittest
from math_engine.slot_group_alternatives import ordered_groups,refine
from math_engine.rollback_alternatives import retain_attempt
from math_engine.source import canonical
from math_engine.forest_composition import restore

class SlotGroupTests(unittest.TestCase):
    def test_disconnected_ordered_groups(self):
        g=ordered_groups({"a","b","c","d"},{("b","a"),("c","d")})
        self.assertEqual({x[0] for x in g},{("b","a"),("c","d")})
        self.assertTrue(all(x[1]=="ORDERED_COMPONENT" for x in g))
    def test_branch_and_cycle_no_invented_order(self):
        for edges in ({("a","b"),("a","c")},{("a","b"),("b","c"),("c","a")}):
            g=ordered_groups({"a","b","c"},edges)
            self.assertEqual({x[0] for x in g},{("a",),("b",),("c",)})
            self.assertTrue(all(x[1]=="UNRESOLVED_COMPONENT_SINGLETON" for x in g))
    def test_control_noop(self):
        self.assertIsNone(refine(None))
    def test_preserve_baseline_and_new_groups(self):
        from verification.test_side_order_evidence import fixture,obs
        from math_engine.side_order_evidence import improve
        a,b,c,raw,r=fixture()
        d="R:0:1:1:0"
        raw[d]=obs("k",14,39,7)
        r["source_glyph_refs"].append((0,1,1,0));r["layout_universe"].append(d)
        r["projected_edges"].append({"kind":"LOWER","source":a,"target":d})
        old=improve(r,raw)
        rec=json.loads(canonical(retain_attempt(r,old)))
        out=refine(rec)
        self.assertEqual(len(out["groups"]),2)
        self.assertEqual(len(out["new_alternatives"]),1)
        self.assertFalse(out["uncovered_attachment_ids"])
        self.assertEqual(len(out["covered_added_ids"]),1)
        self.assertEqual(out["selection"],"NONE")
        self.assertEqual(canonical(out),canonical(refine(rec)))
        g,f=restore(rec)
        for alt in out["new_alternatives"]:alt.validate(f.universe,{r.relation_id for r in g.relations})
        limited=refine(rec,max_groups=1)
        self.assertEqual(limited["slots"][0]["status"],"GROUP_LIMIT")
        self.assertTrue(limited["uncovered_attachment_ids"])
if __name__=="__main__":unittest.main()
