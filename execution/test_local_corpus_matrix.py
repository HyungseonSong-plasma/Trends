import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from execution.local_corpus_matrix import PLAN,MATRIX,load_matrix,expected_rows,setup,seed_checkpoints,merge,page_path
from verification.full_local_checkpoint import atomic
from verification.doclaynet_reference.runner import canonical,digest


class MatrixTests(unittest.TestCase):
    def setUp(self):
        self.plan=json.loads(PLAN.read_text())
        self.matrix=json.loads(MATRIX.read_text())

    def test_balanced_partition(self):
        groups=load_matrix(self.plan,self.matrix)
        self.assertEqual([len(v) for v in groups.values()],[5,5,3])
        self.assertEqual([len(expected_rows(v)) for v in groups.values()],[106,104,106])
        self.assertFalse({"P008","P009"}&{r[0] for v in groups.values() for r in v})

    def test_overlap_and_omission_rejected(self):
        wrong=copy.deepcopy(self.matrix)
        wrong["groups"][1]["papers"][0]=wrong["groups"][0]["papers"][0]
        with self.assertRaisesRegex(ValueError,"overlap or omission"):
            load_matrix(self.plan,wrong)

    def test_seed_and_partial_merge(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/"matrix"
            seed=Path(tmp)/"seed"
            seed.mkdir()
            _,groups,refs,controls,conf,ctx=setup(root)
            atomic(seed/"context.json",conf)
            for group in ("A","B","C"):
                k,row=next((k,r) for k,r in expected_rows(groups[group]).items() if k not in refs)
                row.update(annotation_status="NOT_ANNOTATED",stages={s:{"candidates":3,"evaluation":"NOT_EVALUATED"} for s in ("D3","D4","INTEGRATED")})
                atomic(page_path(seed,k),{"context_sha256":ctx,"row_sha256":digest(canonical(row)),"row":row})
            self.assertEqual(seed_checkpoints(root,seed,groups,refs,conf,ctx),3)
            self.assertEqual(seed_checkpoints(root,seed,groups,refs,conf,ctx),0)
            report=merge(root)
            self.assertFalse(report["complete"])
            self.assertEqual(report["processed_pages"],3)
            self.assertEqual(report["totals"]["INTEGRATED"]["candidates"],9)
            self.assertEqual([g["processed_pages"] for g in report["groups"].values()],[1,1,1])
            self.assertNotIn("annotations",report["totals"]["INTEGRATED"])

    def test_wrong_group_checkpoint_rejected(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/"matrix"
            setup(root)
            (root/"A"/"P002-0001.json").write_text("{}")
            with self.assertRaisesRegex(ValueError,"Unexpected group checkpoint"):
                merge(root)


if __name__=="__main__":
    unittest.main()
