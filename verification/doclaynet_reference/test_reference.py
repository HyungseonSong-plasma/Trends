import unittest
from .runner import assess,review_template,validate_records,canonical,digest


def manifest():
    return {"pages":[{"page_id":"p"}],"regions":[{"region_id":"r"}]}


class GateTests(unittest.TestCase):
    def test_blank_review_is_blocked(self):
        m=manifest()
        r=assess(m,review_template(m))
        self.assertEqual(r["adoption"],"BLOCKED")
        self.assertEqual(r["structural_review"],"INCOMPLETE_OR_NONPASS")

    def test_wrong_digest(self):
        m=manifest()
        r=review_template(m)
        r["manifest_sha256"]="wrong"
        with self.assertRaises(ValueError):
            assess(m,r)

    def test_duplicate_id(self):
        with self.assertRaises(ValueError):
            validate_records([{"id":"p"},{"id":"p"}],["p"],"id",("geometry",))

    def test_unknown_id(self):
        m=manifest()
        r=review_template(m)
        r["pages"][0]["page_id"]="other"
        with self.assertRaises(ValueError):
            assess(m,r)

    def test_evidence_required(self):
        m=manifest()
        r=review_template(m)
        r["regions"][0]["geometry"]="PASS"
        with self.assertRaises(ValueError):
            assess(m,r)

    def test_self_declared_pass_never_adopts(self):
        m=manifest()
        r=review_template(m)
        r.update(reviewer_id="fixture",independent_declaration=True,reviewed_at="2026-01-01T00:00:00+00:00")
        r["pages"][0].update(source_identity="PASS",full_page_completeness="PASS",evidence_locator="fixture")
        r["regions"][0].update(geometry="PASS",evidence_locator="fixture")
        r["rights"].update(decision="PASS",scope="development",evidence_locator="fixture")
        s=assess(m,r)
        self.assertEqual(s["structural_review"],"ALL_REQUIRED_DECLARATIONS_PASS")
        self.assertEqual(s["adoption"],"BLOCKED")

    def test_fail_preserved(self):
        m=manifest()
        r=review_template(m)
        r.update(reviewer_id="fixture",independent_declaration=True,reviewed_at="2026-01-01T00:00:00+00:00")
        r["regions"][0].update(geometry="FAIL",evidence_locator="fixture")
        self.assertEqual(assess(m,r)["region_decisions"]["geometry:FAIL"],1)


if __name__=="__main__":
    unittest.main()
