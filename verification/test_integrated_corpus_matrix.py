import json,tempfile,unittest
from pathlib import Path
from verification.integrated_corpus_matrix import checkpoint,read_checkpoint,draft_metrics
class IntegratedMatrixTests(unittest.TestCase):
    def test_checkpoint_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"page.json";r={"paper":"P001","page":1,"pdf_sha256":"a"*64,"retained":[]}
            checkpoint(p,"ctx",r)
            self.assertEqual(read_checkpoint(p,"ctx",("P001",1),"a"*64),r)
            for ctx,key,sha in (("bad",("P001",1),"a"*64),("ctx",("P002",1),"a"*64),("ctx",("P001",1),"b"*64)):
                with self.assertRaises(ValueError):read_checkpoint(p,ctx,key,sha)
            v=json.loads(p.read_text());v["row"]["page"]=2;p.write_text(json.dumps(v))
            with self.assertRaises(ValueError):read_checkpoint(p,"ctx",("P001",1),"a"*64)
    def test_unannotated_not_negative(self):
        self.assertEqual(draft_metrics(None,[]),{"annotation_status":"NOT_ANNOTATED","evaluation":"NOT_EVALUATED"})
        self.assertEqual(draft_metrics({"refs":[]},[])["matched"],0)
    def test_annotated_identity(self):
        r={"region_id":"r","bbox_1000":[10,10,30,30]}
        q={"candidate_id":"q","bbox_1000":[10,10,30,30]}
        out=draft_metrics({"refs":[r]},[q])
        self.assertEqual(out["matched_ids"],["r"])
if __name__=="__main__":unittest.main()
