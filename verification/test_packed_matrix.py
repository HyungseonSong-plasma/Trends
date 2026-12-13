import unittest
from math_engine.packed_matrix import pack_typed,append_alternatives
from math_engine.forest_composition import restore
from math_engine.source import canonical
from verification.test_forest_composition import fixture,alt,script

class PackedMatrixTests(unittest.TestCase):
    def test_original_nonmaximal_choices(self):
        g,f=restore(fixture(alt("a",[script("a",0,1)],["a"],{0,1}),alt("b",[script("b",2,3)],["b"],{2,3})))
        out=pack_typed(g,f)
        self.assertEqual(out["factors"]["combination_count"],1)
        self.assertEqual(len(out["original_root_sets"]),3)
        self.assertEqual(len(out["roots"]),2)
        self.assertEqual(out["original_root_sets"][0],("unresolved",()))
        self.assertEqual(canonical(out),canonical(pack_typed(g,f)))
    def test_competing_choices(self):
        g,f=restore(fixture(alt("a",[script("a",0,1)],["a"],{0,1}),alt("b",[script("b",0,2)],["b"],{0,2})))
        out=pack_typed(g,f)
        self.assertEqual(out["factors"]["combination_count"],2)
        self.assertEqual(len(out["factors"]["components"]),1)
        self.assertEqual(out["selection"],"NONE")
    def test_zero_candidate_merge(self):
        from verification.packed_corpus_merge import count_page
        row={"pdf_sha256":"a","base_candidate_evidence_sha256":"b","candidates":[],"counts":{}}
        prior={"pdf_sha256":"a","retained_count":0,"layout":{"candidate_evidence_sha256":"b","counts":{}}}
        self.assertEqual(count_page(row,prior)["candidates"],0)
        with self.assertRaises(ValueError):count_page(row,{**prior,"retained_count":1})
    def test_empty_roots_and_delta(self):
        g,f=restore(fixture())
        out=pack_typed(g,f)
        self.assertEqual(out["factors"]["combination_count"],0)
        self.assertEqual(append_alternatives(g,f,(),f.id),f)
        with self.assertRaises(ValueError):append_alternatives(g,f,(),"wrong")
    def test_incomplete_local_search(self):
        from unittest.mock import patch
        from math_engine.packed_forest import factors
        g,f=restore(fixture(alt("a",[script("a",0,1)],["a"],{0,1}),alt("b",[script("b",0,2)],["b"],{0,2})))
        with patch("math_engine.packed_matrix.factors",side_effect=lambda t:factors(t,max_solutions=1)):
            out=pack_typed(g,f)
        self.assertEqual(out["factors"]["status"],"INCOMPLETE")
        self.assertIsNone(out["factors"]["combination_count"])
        self.assertEqual(len(out["original_root_sets"]),3)
if __name__=="__main__":unittest.main()
