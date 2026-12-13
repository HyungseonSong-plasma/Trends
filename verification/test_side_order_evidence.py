import unittest
from types import SimpleNamespace
from math_engine.side_order_evidence import improve,native_pairs,eligible
from math_engine.source import canonical

def obs(t,x,y,size):
    return SimpleNamespace(text=t,origin=(x,y),bbox=(x,y-size,x+size*.4,y+size*.1),size=size)
def fixture():
    a,b,c="R:0:0:0:0","R:0:0:1:0","R:0:1:0:0"
    raw={a:obs("n",10,20,10),b:obs("e",14,21.5,7),c:obs("z",10,40,10)}
    rec={"candidate_id":"q","bundle_id":"a"*64,"source_glyph_refs":[(0,0,0,0),(0,0,1,0),(0,1,0,0)],"layout_universe":[a,b,c,"P:0"],
        "raw_mappings":[{"raw":k,"status":"ACTIVE_MUTUAL","unicode_relation":"AGREE"} for k in raw],
        "projected_edges":[{"kind":k,"source":"P:0","target":v} for k,v in [("ABOVE_RULE",a),("ABOVE_RULE",b),("BELOW_RULE",c)]]}
    return a,b,c,raw,rec
class SideOrderTests(unittest.TestCase):
    def test_contextual_script_and_fraction(self):
        a,b,c,raw,r=fixture()
        out=improve(r,raw)
        self.assertEqual(len(out["added_evidence"]),1)
        self.assertEqual(out["added_evidence"][0]["kind"],"LOWER")
        self.assertEqual(out["result"]["counts"]["fractions"],1)
        self.assertEqual(out["result"]["counts"]["nested_edges"],1)
        self.assertEqual(out["result"]["counts"]["structured_leaves"],4)
        self.assertFalse(out["rollback"])
        self.assertEqual(canonical(out),canonical(improve(r,raw)))
    def test_competing_attachment_not_overridden(self):
        a,b,c,raw,r=fixture()
        r["projected_edges"].append({"kind":"UPPER","source":c,"target":b})
        self.assertFalse(improve(r,raw)["added_evidence"])
    def test_unmatched_or_disagree(self):
        for status,agreement in (("ACTIVE_MUTUAL","DISAGREE"),("UNMATCHED","AGREE")):
            a,b,c,raw,r=fixture()
            r["raw_mappings"][1].update(status=status,unicode_relation=agreement)
            self.assertFalse(improve(r,raw)["added_evidence"])
    def test_no_scope_expansion_or_cross_line(self):
        a,b,c,raw,r=fixture()
        self.assertIsNone(eligible(a,c,raw))
        r["projected_edges"].pop(1)
        self.assertFalse(improve(r,raw)["added_evidence"])
    def test_intervening_native_glyph(self):
        a,b,c,raw,r=fixture()
        raw["R:0:0:0:1"]=obs("+",12,20,10)
        self.assertNotIn((a,b),native_pairs(raw))
        self.assertFalse(improve(r,raw)["added_evidence"])
    def test_no_loss_rollback(self):
        a,b,c,raw,r=fixture()
        d="R:0:1:1:0"
        raw[d]=obs("k",14,39,7)
        r["source_glyph_refs"].append((0,1,1,0))
        r["layout_universe"].append(d)
        r["projected_edges"].append({"kind":"UPPER","source":a,"target":d})
        out=improve(r,raw)
        self.assertTrue(out["rollback"])
        self.assertEqual(out["result"]["counts"]["scripts"],1)
        self.assertEqual(out["result"]["counts"]["fractions"],0)
if __name__=="__main__":unittest.main()
