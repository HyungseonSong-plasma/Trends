import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import Feature
from .runner import candidates,detect_pdf

CONFIG={"blocked":"not_all_blocked","gutter":"all","id":869,"labels":"at_most_one","max_lines":24,"mean_words":1,"seed":"strict_or_label"}


def native_line(strict=True):
    box=(10,10,30,20)
    ref=(0,0,0,0)
    feature=Feature(ref,box,(10,20),"relation" if strict else "symbol")
    return Line((0,0),box,frozenset({ref}),None,False,0 if strict else 2,strict,strict,False,(feature,))


class PreparationTests(unittest.TestCase):
    def test_existing_candidates_subset(self):
        l=native_line()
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
        l=native_line(strict=False)
        p=SourcePage("opaque",1,100,100,None,(l,),(),())
        out=candidates(p,CONFIG)
        self.assertTrue(out)
        self.assertTrue(all(q["stages"]==["D3"] for q in out))

    def test_candidate_has_no_raw_text(self):
        l=native_line()
        p=SourcePage("opaque",1,100,100,None,(l,),(),())
        for q in candidates(p,CONFIG):
            self.assertEqual(set(q),{"candidate_id","bbox_1000","line_refs","glyph_refs","stages"})


    def test_mismatched_feature_membership_rejected(self):
        l=replace(native_line(),features=())
        p=SourcePage("opaque",1,100,100,None,(l,),(),())
        with self.assertRaisesRegex(ValueError,"Native feature membership drift"):
            candidates(p,CONFIG)

    def test_duplicate_native_glyph_rejected(self):
        l=native_line()
        p=SourcePage("opaque",1,100,100,None,(l,replace(l,ref=(0,1))),(),())
        with self.assertRaisesRegex(ValueError,"Duplicate native glyph identity"):
            candidates(p,CONFIG)

    def test_real_pdf_source_pipeline(self):
        import pymupdf
        with pymupdf.open() as doc:
            page=doc.new_page(width=200,height=200)
            page.insert_text((30,40),"x = 2")
            data=doc.tobytes()
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"source.pdf"
            result=detect_pdf(data,"fixture",CONFIG,path)
            self.assertFalse(path.exists())
        self.assertGreater(result["D3"],0)
        self.assertLessEqual(result["D4"],result["D3"])
        self.assertEqual(len(result["candidates"]),result["D3"])
        self.assertTrue(all(q["glyph_refs"] for q in result["candidates"]))


if __name__=="__main__":
    unittest.main()
