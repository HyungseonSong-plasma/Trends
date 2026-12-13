import unittest
from unittest.mock import patch
from verification.doclaynet_reference.runner import canonical,digest
from execution.recovery_matrix import aggregate,assess,verify_base

class RecoveryMatrixTests(unittest.TestCase):
    def test_candidate_identity_guard(self):
        qs={"D3":[{"candidate_id":"a"}],"D4":[],"INTEGRATED":[]}
        old={"stages":{k:{"candidate_sha256":digest(canonical(v)),"candidates":len(v)} for k,v in qs.items()}}
        verify_base(qs,old)
        qs["D3"][0]["candidate_id"]="b"
        with self.assertRaisesRegex(ValueError,"replay mismatch"):
            verify_base(qs,old)

    def test_unannotated_denominator(self):
        row={"candidates":6,"baseline_candidates":5,"added":1,"channel_additions":{"HALF_COLUMN":1},"evaluation":"NOT_EVALUATED"}
        r=aggregate([row])
        self.assertEqual(r["counts"]["unannotated_pages"],1)
        self.assertNotIn("annotations",r["counts"])
        self.assertEqual(r["counts"]["added"],1)

    def test_lost_and_gained_are_not_net_only(self):
        r=aggregate([{"candidates":8,"baseline_candidates":5,"added":3,"channel_additions":{"GLYPH_SUFFIX":3},
                      "evaluation":"DRAFT_DIAGNOSTIC","annotations":3,"baseline_matched":1,"covered":2,"matched":2,
                      "lost":["a"],"gained":["b","c"],"unmatched_ids":["a"]}])
        self.assertEqual(r["lost"],["a"])
        self.assertEqual(r["gained"],["b","c"])
        self.assertEqual(r["counts"]["matched"],2)

if __name__=="__main__":
    unittest.main()
