import unittest
from unittest.mock import patch
from types import SimpleNamespace
from verification.algorithm_search.search import Line,SourcePage
from .runner import candidates,digest

CONFIG={"blocked":"not_all_blocked","gutter":"all","id":869,"labels":"at_most_one","max_lines":24,"mean_words":1,"seed":"strict_or_label"}


class PreparationTests(unittest.TestCase):
    def test_existing_candidates_subset(self):
        l=Line((0,0),(10,10,30,20),frozenset({(0,0,0,0)}),None,False,0,True,True,False)
        p=SourcePage("opaque",1,100,100,None,(l,),(),())
        out=candidates(p,CONFIG)
        self.assertTrue(out)
        self.assertTrue(all("D3" in q["stages"] for q in out))
        self.assertTrue(any("D4" in q["stages"] for q in out))
        self.assertEqual(out,candidates(p,CONFIG))

    def test_no_annotation_input(self):
        import inspect
        from .runner import detect_pdf,source_page
        self.assertEqual(list(inspect.signature(detect_pdf).parameters),["pdf_bytes","opaque_id","config","path"])
        self.assertEqual(list(inspect.signature(source_page).parameters),["path","opaque_id"])

    def test_plain_text_gate(self):
        l=Line((0,0),(10,10,30,20),frozenset({(0,0,0,0)}),None,False,2,False,False,False)
        p=SourcePage("opaque",1,100,100,None,(l,),(),())
        out=candidates(p,CONFIG)
        self.assertTrue(out)
        self.assertTrue(all(q["stages"]==["D3"] for q in out))

    def test_candidate_has_no_raw_text(self):
        l=Line((0,0),(10,10,30,20),frozenset({(0,0,0,0)}),None,False,0,True,True,False)
        p=SourcePage("opaque",1,100,100,None,(l,),(),())
        for q in candidates(p,CONFIG):
            self.assertEqual(set(q),{"candidate_id","bbox_1000","line_refs","glyph_refs","stages"})


if __name__=="__main__":
    unittest.main()
