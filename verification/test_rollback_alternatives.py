import unittest
from math_engine.side_order_evidence import improve
from math_engine.rollback_alternatives import retain_attempt
from math_engine.source import canonical
from verification.test_side_order_evidence import fixture,obs
class RollbackTests(unittest.TestCase):
    def setup_case(self):
        a,b,c,raw,r=fixture()
        d="R:0:1:1:0"
        raw[d]=obs("k",14,39,7)
        r["source_glyph_refs"].append((0,1,1,0))
        r["layout_universe"].append(d)
        r["projected_edges"].append({"kind":"UPPER","source":a,"target":d})
        return r,improve(r,raw)
    def test_expansion_preserves_original(self):
        r,old=self.setup_case()
        out=retain_attempt(r,old)
        self.assertTrue(old["rollback"])
        self.assertEqual(out["changes"][0]["kind"],"EXPANDED")
        self.assertEqual(out["forest"].alternatives[:2],old["result"]["forest"].alternatives)
        self.assertEqual(len(out["novel_alternative_ids"]),1)
        self.assertIsNone(out["forest"].selected_alternative_id)
        self.assertEqual(canonical(out),canonical(retain_attempt(r,old)))
    def test_tampered_old_result_rejected(self):
        r,old=self.setup_case()
        with self.assertRaises(ValueError):retain_attempt(r,{**old,"attempted_lost_nodes":()})
        with self.assertRaises(ValueError):retain_attempt(r,{**old,"prior_fusion_sha256":"bad"})
    def test_nonrollback_rejected(self):
        a,b,c,raw,r=fixture()
        with self.assertRaises(ValueError):retain_attempt(r,improve(r,raw))
    def test_missing_node_abstention(self):
        a,b,c,raw,r=fixture()
        d="R:0:1:1:0"
        raw[d]=obs("k",14,39,7)
        r["source_glyph_refs"].append((0,1,1,0));r["layout_universe"].append(d)
        r["projected_edges"].append({"kind":"LOWER","source":a,"target":d})
        old=improve(r,raw)
        self.assertTrue(old["rollback"])
        out=retain_attempt(r,old)
        self.assertEqual(out["changes"][0]["kind"],"ABSENT")
        self.assertEqual(out["status"],"NO_DISTINCT_STRUCTURED_ATTEMPT")
        self.assertEqual(out["forest"].alternatives,old["result"]["forest"].alternatives)
if __name__=="__main__":unittest.main()
