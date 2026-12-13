import unittest
from .runner import assess,review_template,validate_records,canonical,digest,build_manifest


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



def roster_fixture():
    # 30 positive, 30 negative, 40 diagnostic pages. A real zero-region
    # annotation is distinct from an omitted archived region.
    samples=[]
    records=[]
    facts={}
    for i in range(100):
        role="positive" if i<30 else "negative" if i<60 else "prior_shard_diagnostic"
        cat=[3] if i<30 else [] if i==30 else [1]
        h=f"hash-{i}"
        key=("train",i)
        samples.append({"shard":key[0],"row":i,"role":role,
                        "primary":{"page_hash":h,"pdf_sha256":f"pdf-{i}","formula_regions":cat.count(3),"status":"DIAGNOSTIC_ONLY"}})
        facts[key]={"page_hash":h,"pdf_sha256":f"pdf-{i}","category_ids":cat,
                    "cell_counts":[1]*len(cat),"document_category":"scientific_articles" if i<60 else "financial_reports",
                    "bounds_invalid":False}
        for index,c in enumerate(cat):
            records.append({"shard":key[0],"row":i,"page_hash":h,"role":role,"region":index,
                            "region_id":digest(canonical([key[0],i,h,index])),"category":c,"cells":1,"primary_deficit":0})
    evidence={"adoption":"BLOCKED","default_changed":False,"region_records":records,"samples":samples,"quarantine":[]}
    plan={"revision":"fixture","source_artifact":{},"expected":{"regions":99,"quarantined_rows":0,"formula_regions":30,
          "formula_cells":30,"primary_deficit":0,"positive_pages":30,"negative_pages":30}}
    return evidence,plan,facts


class ProvenanceTests(unittest.TestCase):
    def test_confirmed_empty_negative_preserved(self):
        e,p,f=roster_fixture()
        m=build_manifest(e,p,f)
        self.assertEqual(len(m["pages"]),60)
        self.assertEqual(len(m["source_roster_audit"]),100)
        self.assertEqual(m["source_confirmed_empty_pages"][0]["row"],30)
        self.assertEqual(next(x for x in m["pages"] if x["row"]==30)["formula_region_ids"],[])

    def test_missing_region_not_treated_as_empty(self):
        e,p,f=roster_fixture()
        f[("train",30)]["category_ids"]=[1]
        f[("train",30)]["cell_counts"]=[1]
        with self.assertRaisesRegex(ValueError,"Region count differs from source"):
            build_manifest(e,p,f)

    def test_hash_mismatch(self):
        e,p,f=roster_fixture()
        f[("train",30)]["page_hash"]="different"
        with self.assertRaisesRegex(ValueError,"Archive/source page hash mismatch"):
            build_manifest(e,p,f)

    def test_pdf_digest_mismatch(self):
        e,p,f=roster_fixture()
        f[("train",30)]["pdf_sha256"]="different"
        with self.assertRaisesRegex(ValueError,"Archive/source PDF digest mismatch"):
            build_manifest(e,p,f)

    def test_region_role_mismatch(self):
        e,p,f=roster_fixture()
        e["region_records"][-1]["role"]="negative"
        with self.assertRaisesRegex(ValueError,"Region role mismatch"):
            build_manifest(e,p,f)

    def test_region_source_category_mismatch(self):
        e,p,f=roster_fixture()
        f[("train",31)]["category_ids"]=[2]
        with self.assertRaisesRegex(ValueError,"Source annotation mismatch"):
            build_manifest(e,p,f)

    def test_orphan_region_rejected(self):
        e,p,f=roster_fixture()
        r=e["region_records"][-1]
        r["row"]=999
        r["region_id"]=digest(canonical([r["shard"],999,r["page_hash"],r["region"]]))
        with self.assertRaisesRegex(ValueError,"Region count differs from source"):
            build_manifest(e,p,f)


if __name__=="__main__":
    unittest.main()
