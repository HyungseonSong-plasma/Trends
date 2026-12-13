import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import pymupdf
from reader.page_ir_adapter import adapt,MuPDFPageAdapter,_path_geometry,_unicode

class AdapterTests(unittest.TestCase):
    def test_native_api_fixture(self):
        with TemporaryDirectory() as d:
            path=Path(d)/"source.pdf"
            with pymupdf.open() as doc:
                p=doc.new_page(width=200,height=200)
                p.insert_text((20,30),"x = 2",fontname="helv",fontsize=12)
                p.draw_rect(pymupdf.Rect(20,50,80,51),color=None,fill=(0,0,0))
                p.draw_line((20,70),(80,70))
                doc.save(path)
            sha=sha256(path.read_bytes()).hexdigest()
            with pymupdf.open(path) as doc:
                a=adapt(doc[0],sha)
                z=adapt(doc[0],sha)
                self.assertEqual(a.page.id,z.page.id)
                self.assertEqual(a.counts,z.counts)
                c=dict(a.counts)
                self.assertEqual(c["trace_glyph_occurrences"],c["glyphs"]+c["rejected_glyph_geometry"])
                self.assertGreater(c["glyph_id_known"],0)
                self.assertEqual(c["drawing_occurrences"],2)
                self.assertEqual(c["retained_drawings"],1)
                self.assertEqual(c["rejected_drawing_geometry"],1)
                self.assertTrue(all(g.character_code_hex is None and g.transform is None for g in a.page.glyphs))
            self.assertEqual(MuPDFPageAdapter().read_page(path,1).id,a.page.id)
            with self.assertRaises(ValueError):MuPDFPageAdapter().read_page(path,2)
    def test_path_tags_and_unknown(self):
        self.assertEqual(_path_geometry([("l",pymupdf.Point(1,2),pymupdf.Point(3,4))]),(1,1,2,3,4))
        self.assertIsNone(_path_geometry([("unknown",)]))
    def test_unicode_not_invented(self):
        self.assertEqual(_unicode(0x2211),"∑")
        for c in (-1,0xd800,0x110000,None):self.assertIsNone(_unicode(c))
    def test_unsupported_rotation(self):
        with pymupdf.open() as doc:
            p=doc.new_page()
            p.set_rotation(90)
            with self.assertRaises(ValueError):adapt(p,"a"*64)

if __name__=="__main__":unittest.main()
