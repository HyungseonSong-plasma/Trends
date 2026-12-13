import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
from verification.full_local_corpus import PLAN,FRESH_PLAN,proposals,source_document
from verification.doclaynet_detector.runner import candidates
from verification.doclaynet_additive.runner import replay_features
from verification.doclaynet_bands.runner import new_candidates
from verification.doclaynet_integrated.runner import combine
from verification.doclaynet_reference.runner import canonical,digest
from verification.full_local_checkpoint import atomic,read_record,summary


class CheckpointTests(unittest.TestCase):
    def test_exact_candidate_parity(self):
        import pymupdf
        controls=json.loads(FRESH_PLAN.read_text())["controls"]
        with TemporaryDirectory() as d:
            path=Path(d)/"fixture.pdf"
            with pymupdf.open() as doc:
                for _ in range(2):
                    page=doc.new_page(width=300,height=300)
                    for i,t in enumerate(("x = 2","y + z = 3","ordinary text","(2)")):
                        page.insert_text((20,30+20*i),t)
                doc.save(path)
            for p in source_document(path,"fixture",2):
                p=replace(p,paper="fixture-"+str(p.page))
                qs=candidates(p,controls["D4"])
                fs,_=replay_features(p,qs,controls["D4"])
                existing={canonical([q["bbox_1000"],sorted(q["glyph_refs"])]) for q in qs}
                bands=new_candidates(p,controls["band"],existing)
                fused=combine(qs,fs,controls["D4"],controls["additive"],bands)
                legacy={"D3":qs,"D4":[q for q in fused if q["channel"]=="D4"],"INTEGRATED":fused}
                self.assertEqual(canonical(proposals(p,controls)),canonical(legacy))

    def test_checkpoint_identity_and_integrity(self):
        row={"paper":"P001","page":1,"pdf_sha256":"test","annotation_status":"NOT_ANNOTATED",
             "stages":{k:{"candidates":3,"evaluation":"NOT_EVALUATED"} for k in ("D3","D4","INTEGRATED")}}
        expected={"paper":"P001","page":1,"pdf_sha256":"test"}
        with TemporaryDirectory() as d:
            path=Path(d)/"page.json"
            data={"context_sha256":"ctx","row_sha256":digest(canonical(row)),"row":row}
            atomic(path,data)
            self.assertEqual(read_record(path,"ctx",expected,None),row)
            with self.assertRaisesRegex(ValueError,"context drift"):
                read_record(path,"other",expected,None)
            data["row"]["page"]=2
            atomic(path,data)
            with self.assertRaisesRegex(ValueError,"row digest mismatch"):
                read_record(path,"ctx",expected,None)

    def test_partial_not_complete(self):
        plan=json.loads(PLAN.read_text())
        r=summary([],plan,"ctx")
        self.assertFalse(r["complete"])
        self.assertEqual(r["expected_pages"],316)


if __name__=="__main__":
    unittest.main()
