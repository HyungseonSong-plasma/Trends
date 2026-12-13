import unittest
from copy import deepcopy
from math_engine.layout_review import template,validate_blind,validate_comparison,CHECKS
from math_engine.source import digest

def fixture():
    b={"version":"1.0","stage":"BLIND","cases":[{"case_id":"C01","evidence_ids":["C01:detail","R:0"]}]}
    c={"version":"1.0","stage":"COMPARISON","blind_manifest_sha256":digest(b),"cases":[{"case_id":"C01","blind_case_sha256":digest(b["cases"][0]),"hypothesis_ids":["C01-H1","C01-H2"],"evidence_ids":["C01:detail","R:0","C01-H1","C01-H2"]}]}
    br,cr=template(b),template(c)
    for x in (br,cr):
        x.update(reviewer="reviewer-fixture",declaration="INDEPENDENT_HUMAN_REVIEW")
    br["answers"][0].update(status="PROPOSED",ordered_structure="script(base,upper)",evidence_ids=["R:0"],notes="fixture")
    cr["blind_response_sha256"]=digest(br)
    return b,br,c,cr

class ReviewTests(unittest.TestCase):
    def test_blank_not_review(self):
        b,br,c,cr=fixture()
        with self.assertRaises(ValueError):validate_blind(b,template(b))
    def test_blind_binding(self):
        b,br,c,cr=fixture()
        self.assertEqual(validate_blind(b,br),digest(br))
        for field,value in (("manifest_sha256","bad"),("declaration","SYNTHETIC"),("answers",[])):
            d=deepcopy(br);d[field]=value
            with self.assertRaises(ValueError):validate_blind(b,d)
    def test_unknown_or_foreign_evidence(self):
        b,br,c,cr=fixture()
        d=deepcopy(br);d["answers"][0]["evidence_ids"]=["foreign"]
        with self.assertRaises(ValueError):validate_blind(b,d)
        d=deepcopy(br);d["answers"][0]["status"]="UNKNOWN"
        with self.assertRaises(ValueError):validate_blind(b,d)
    def test_intake_never_admits(self):
        b,br,c,cr=fixture()
        self.assertEqual(validate_comparison(b,br,c,cr)["semantic_admission"],"BLOCKED")
        a=cr["answers"][0]
        a.update(decision="PREFER_HYPOTHESIS",hypothesis_id="C01-H1",notes="fixture")
        with self.assertRaises(ValueError):validate_comparison(b,br,c,cr)
        for k in CHECKS:a["checks"][k]={"status":"PASS","evidence_ids":["C01:detail"],"notes":"fixture only"}
        self.assertEqual(validate_comparison(b,br,c,cr)["status"],"INTAKE_VALIDATED_ONLY")
        self.assertEqual(validate_comparison(b,br,c,cr)["reviewer_authenticity"],"NOT_VERIFIED")
    def test_stale_blind_response_and_checks(self):
        b,br,c,cr=fixture()
        br["answers"][0]["notes"]="edited after lock"
        with self.assertRaises(ValueError):validate_comparison(b,br,c,cr)
        cr["blind_response_sha256"]=digest(br)
        del cr["answers"][0]["checks"]["scope"]
        with self.assertRaises(ValueError):validate_comparison(b,br,c,cr)
    def test_case_link_and_roster(self):
        b,br,c,cr=fixture()
        c["cases"][0]["blind_case_sha256"]="wrong"
        cr["manifest_sha256"]=digest(c)
        cr["answers"][0]["case_sha256"]=digest(c["cases"][0])
        with self.assertRaises(ValueError):validate_comparison(b,br,c,cr)
if __name__=="__main__":unittest.main()
