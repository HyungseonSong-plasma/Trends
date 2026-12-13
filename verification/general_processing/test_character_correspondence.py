"""Independent fixtures and abstention controls for conditional correspondence."""
from copy import deepcopy
import unittest

from .character_occurrence_audit import CASES,fixture
from .character_correspondence import reconcile,verify,match_ordered
from .text_font_audit import authored_pdf


def run(content,crop=False,unknown=False):
    data=fixture(content,crop,unknown)
    return data,reconcile(data,1,trusted_fixture=True)


class CorrespondenceTests(unittest.TestCase):
    def test_known_fixture_links(self):
        for name,content,_,want,crop,unknown in CASES:
            if unknown:
                continue
            with self.subTest(name=name):
                data,r=run(content,crop)
                self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
                self.assertEqual([x["source_code"] for x in r["links"]],list(map(ord,want)))
                self.assertEqual(r["unmatched_source_refs"],[])
                self.assertEqual(r["unmatched_trace_refs"],[])
                self.assertTrue(verify(r,data,1,trusted_fixture=True))
                # Each known fixture is one paint channel. Source-order identities
                # are independently authored, not inferred from text multiplicity.
                obs=r["observation"]["trace_refs"]
                self.assertEqual([x["trace_refs"] for x in r["links"]],
                                 [[[x["span_index"],x["char_index"]]] for x in obs])

    def test_two_distinct_overprints(self):
        _,r=run(CASES[1][1])
        self.assertEqual(r["status"],"CONDITIONAL_MATCH")
        self.assertEqual([x["source_ref"] for x in r["links"]],[[3,0,0],[8,0,0]])
        self.assertEqual([x["trace_refs"] for x in r["links"]],[[[0,0]],[[1,0]]])

    def test_one_fill_stroke(self):
        _,r=run(b"BT /F1 12 Tf 2 Tr 1 0 0 1 30 240 Tm (X) Tj ET")
        self.assertEqual(r["status"],"CONDITIONAL_MATCH")
        self.assertEqual(r["links"],[{"source_ref":[4,0,0],"source_code":88,
                                      "trace_refs":[[0,0],[1,0]],"paint_types":[0,1]}])

    def test_multi_character_fill_stroke_and_mixed_modes(self):
        _,r=run(b"BT /F1 12 Tf 2 Tr 1 0 0 1 30 240 Tm (AB) Tj 0 Tr 1 0 0 1 30 210 Tm (C) Tj ET")
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual([x["source_ref"] for x in r["links"]],[[4,0,0],[4,0,1],[7,0,0]])
        self.assertEqual([x["trace_refs"] for x in r["links"]],[[[0,0],[1,0]],[[0,1],[1,1]],[[2,0]]])
        self.assertEqual([x["paint_types"] for x in r["links"]],[[0,1],[0,1],[0]])

    def test_unsupported_mappings(self):
        data,r=run(CASES[-1][1],unknown=True)
        self.assertEqual((r["status"],r["reason"]),("UNSUPPORTED","UNSUPPORTED_FONT_MAPPING"))
        self.assertEqual(r["links"],[])
        self.assertEqual(len(r["unmatched_source_refs"]),1)
        self.assertEqual(len(r["unmatched_trace_refs"]),1)
        data=authored_pdf()
        for page,reason in ((1,"UNSUPPORTED_CODE_OR_MODE"),(2,"UNSUPPORTED_FONT_MAPPING")):
            r=reconcile(data,page,trusted_fixture=True)
            self.assertEqual((r["status"],r["reason"]),("UNSUPPORTED",reason))
            self.assertEqual(r["links"],[])

    def test_ordered_channel_rejection_and_alternate_interleaving(self):
        rows=[{"source_code":c,"render_mode":2,"operator_index":0,"operand_index":0,"byte_offset":i}
              for i,c in enumerate((65,66))]
        tokens=[(0,0,65,1),(1,0,65,0),(0,1,66,1),(1,1,66,0)]
        links,reason=match_ordered(rows,tokens)
        self.assertIsNone(reason)
        self.assertEqual([x["trace_refs"] for x in links],[[[1,0],[0,0]],[[1,1],[0,1]]])
        for bad in (tokens[:-1],tokens+[tokens[-1]],tokens[::-1],
                    [(0,0,65,1),(1,0,65,0),(0,1,66,1),(1,1,67,0)]):
            self.assertIsNone(match_ordered(rows,bad)[0])

    def test_replay_and_tamper(self):
        data,r=run(CASES[0][1])
        self.assertTrue(verify(r,data,1,trusted_fixture=True))
        bad=deepcopy(r)
        bad["links"][0]["trace_refs"]=[[0,999]]
        with self.assertRaises(ValueError):
            verify(bad,data,1,trusted_fixture=True)
        with self.assertRaises(ValueError):
            reconcile(data,1)


if __name__=="__main__":
    unittest.main()
