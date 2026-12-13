import unittest
from types import SimpleNamespace
from math_engine.scope_coverage_audit import audit_page,page_inventory
from math_engine.recursive_scope import rid

OPS={"∫":"INTEGRAL","∑":"SUM","√":"SQUARE_ROOT"}
def glyph(t,x,y,h,w=4):
    return SimpleNamespace(text=t,origin=(x,y),bbox=(x,y-h*.8,x+w,y+h*.2),size=h)
def fixture():
    ks=[rid((0,0,i,0)) for i in range(8)]
    raw=dict(zip(ks,[glyph("e",10,30,10,5),glyph("−",15,26,7,5),glyph("η",20,26,7),glyph("2",24,23,5),glyph("+",29,30,10),glyph("∫",40,30,10),glyph("√",50,30,10),glyph("Σ",60,30,10)]))
    return ks,raw
def rec(cid,keys,disagree=()):
    return {"candidate_id":cid,"layout_universe":keys,"raw_mappings":[{"raw":k,"status":"ACTIVE_MUTUAL","unicode_relation":"DISAGREE" if k in disagree else "AGREE"} for k in keys]}
class ScopeCoverageTests(unittest.TestCase):
    def test_unique_page_anchors_vs_repeated_candidate_occurrences(self):
        k,r=fixture()
        out=audit_page(r,[rec("a",k[:6]),rec("b",k[5:6])],OPS,[k[5]])
        c=out["counts"]
        self.assertEqual(c["page_operator_anchors"],2)
        self.assertEqual(c["candidate_operator_occurrences"],2)
        self.assertEqual(c["covered_operator_anchors"],1)
        self.assertEqual(c["uncovered_operator_anchors"],1)
        self.assertEqual(c["frozen_window_anchors"],1)
        self.assertEqual(c["nested_hypotheses"],1)
        self.assertEqual(out["scope_completeness"],"UNKNOWN")
        self.assertEqual(out["semantic_ast"],"BLOCKED")
        self.assertTrue(all(a["scope_status"]=="NOT_EVALUATED" for a in out["anchors"]))
        self.assertEqual(set(page_inventory(r,OPS)),{k[5],k[6]})
    def test_empty_candidates_do_not_hide_anchors(self):
        k,r=fixture()
        out=audit_page(r,[],OPS)
        self.assertEqual(out["counts"]["uncovered_operator_anchors"],2)
        self.assertEqual(out["candidates"],[])
        self.assertEqual(audit_page({},[],OPS)["anchors"],[])
    def test_native_gap_and_disagreement_abstain(self):
        k,r=fixture()
        for row in (rec("gap",k[:3]),rec("conflict",k[:4],[k[2]])):
            out=audit_page(r,[row],OPS)
            self.assertEqual(out["counts"]["nested_hypotheses"],0)
            self.assertGreater(out["counts"]["native_extent_abstentions"],0)
    def test_invalid_rosters_rejected(self):
        k,r=fixture()
        for rows,pins in (([rec("a",k[:1]),rec("a",k[:1])],[]),([rec("a",["R:9:9:9:9"])],[]),([],[k[7]])):
            with self.assertRaises(ValueError):audit_page(r,rows,OPS,pins)
        broken=rec("a",k[:1]);broken["raw_mappings"]=[]
        with self.assertRaises(ValueError):audit_page(r,[broken],OPS)
if __name__=="__main__":unittest.main()
