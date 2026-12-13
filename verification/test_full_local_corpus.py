import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from verification.full_local_corpus import PLAN,eligible_papers,references,source_document,assess_page
from verification.doclaynet_fresh.runner import PLAN as FRESH_PLAN
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import Feature


class FullCorpusTests(unittest.TestCase):
    def setUp(self):
        self.plan=json.loads(PLAN.read_text())
        self.controls=json.loads(FRESH_PLAN.read_text())["controls"]

    def test_full_scope_and_holdout(self):
        active=eligible_papers(self.plan)
        self.assertEqual(len(active),13)
        self.assertEqual(sum(r[4] for r in active),316)
        self.assertFalse({"P008","P009"}&{r[0] for r in active})

    def test_existing_reference_denominator(self):
        rs=references(self.plan)
        self.assertEqual(len(rs),102)
        self.assertEqual(sum(len(r["refs"]) for r in rs.values()),241)
        self.assertEqual(len({key[0] for key in rs}),13)

    def test_missing_reference_not_negative(self):
        b=(10,10,20,20)
        ref=(0,0,0,0)
        l=Line((0,0),b,frozenset({ref}),None,False,0,True,True,False,(Feature(ref,b,(10,20),"relation"),))
        page=SourcePage("fixture",1,100,100,None,(l,),(),())
        u=assess_page(page,self.controls)
        a=assess_page(page,self.controls,{"points":[100,100],"rotation":0,"refs":[]})
        self.assertEqual(u["annotation_status"],"NOT_ANNOTATED")
        self.assertEqual(u["stages"]["INTEGRATED"]["evaluation"],"NOT_EVALUATED")
        self.assertNotIn("matched",u["stages"]["INTEGRATED"])
        self.assertEqual(a["stages"]["INTEGRATED"]["annotations"],0)
        self.assertEqual(u["stages"]["INTEGRATED"]["candidate_sha256"],a["stages"]["INTEGRATED"]["candidate_sha256"])

    def test_multipage_source_pipeline(self):
        import pymupdf
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.pdf"
            with pymupdf.open() as d:
                for text in ("x = 2","y = 3"):
                    d.new_page(width=200,height=200).insert_text((20,40),text)
                d.save(p)
            native=list(source_document(p,"fixture",2))
            self.assertEqual([x.page for x in native],[1,2])
            self.assertTrue(all(x.lines for x in native))
            for x in native:
                self.assertGreater(assess_page(x,self.controls)["stages"]["D3"]["candidates"],0)

    def test_holdout_not_read_by_preflight(self):
        from verification.full_local_corpus import run
        with patch("verification.full_local_corpus.preflight",side_effect=ValueError("fixture stop")) as f:
            with self.assertRaisesRegex(ValueError,"fixture stop"):
                run(Path("/unused"))
            roster=f.call_args.args[1]["papers"]
            self.assertEqual(len(roster),13)
            self.assertFalse({"P008","P009"}&{r[0] for r in roster})


if __name__=="__main__":
    unittest.main()
