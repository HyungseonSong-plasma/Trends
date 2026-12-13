import unittest
from collections import Counter
from .runner import compare,geometry_allowed,top_left,alternative_bag
from .pdfminer_adapter import extract


class CrossEngineTests(unittest.TestCase):
    def test_deficit_partition(self):
        d=compare(Counter("aabc"),Counter("a"),Counter("ab"))
        self.assertEqual((d["primary_deficit"],d["alternative_deficit"],d["common_deficit"],d["recovered_by_alternative"],d["alternative_only_deficit"]),(3,2,2,1,0))

    def test_alternative_only_deficit(self):
        d=compare(Counter("a+b"),Counter("a+"),Counter("ab"))
        self.assertEqual((d["common_deficit"],d["recovered_by_alternative"],d["alternative_only_deficit"]),(0,1,1))

    def test_top_left(self):
        self.assertEqual(top_left([10,20,30,40],100),[10,60,30,80])

    def test_geometry_guard(self):
        p={"status":"DIAGNOSTIC_ONLY","rotation":0,"crop_origin":[0,0],"points":[100,200]}
        a={"status":"TEXT_AVAILABLE","page_bbox":[0,0,100,200]}
        self.assertTrue(geometry_allowed(p,a))
        self.assertFalse(geometry_allowed({**p,"crop_origin":[3,0]},a))
        self.assertFalse(geometry_allowed(p,{**a,"page_bbox":[0,0,100,205]}))

    def test_actual_pdf_parser(self):
        import pymupdf
        with pymupdf.open() as doc:
            p=doc.new_page(width=100,height=100)
            p.insert_text((10,30),"a+b")
            data=doc.tobytes()
        status,glyphs=extract(data)
        self.assertEqual(status["status"],"TEXT_AVAILABLE")
        self.assertEqual(alternative_bag(glyphs),Counter("a+b"))

    def test_no_text(self):
        import pymupdf
        with pymupdf.open() as doc:
            doc.new_page(width=100,height=100)
            data=doc.tobytes()
        status,glyphs=extract(data)
        self.assertEqual(status["status"],"NO_TEXT")
        self.assertFalse(glyphs)


if __name__=="__main__":
    unittest.main()
