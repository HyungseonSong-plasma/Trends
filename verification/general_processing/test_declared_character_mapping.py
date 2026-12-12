"""Authored codepoint oracles; compare native channels without claiming identity."""
import unittest
from copy import deepcopy

from .declared_character_mapping import audit,parse_cmap,verify
from .source_character_inventory import Unsupported
from .text_font_audit import CMAP,authored_pdf,stream
from .page_extraction_audit import pdf


def cmap(width,body):
    return (CMAP[:CMAP.index(b"1 begincodespacerange")]+
            b"1 begincodespacerange\n<"+b"00"*width+b"> <"+b"FF"*width+
            b">\nendcodespacerange\n"+body+b"\n"+
            CMAP[CMAP.index(b"endcmap"):])


def composite(mapping,encoded=b"000100020003"):
    return pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [4 0 R] >>",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /Helvetica /Encoding /Identity-H /DescendantFonts [6 0 R] /ToUnicode 8 0 R >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
        stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm <"+encoded+b"> Tj ET"),
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Helvetica /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor 7 0 R /DW 600 /CIDToGIDMap /Identity >>",
        b"<< /Type /FontDescriptor /FontName /Helvetica /Flags 32 /FontBBox [-200 -250 1000 900] /ItalicAngle 0 /Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 >>",
        stream(mapping)
    ])


class MappingTests(unittest.TestCase):
    def test_reuse_prior_simple_font_pages(self):
        data=authored_pdf()
        cases=[(1,["41","80","E9"],[[65],[0x20ac],[233]]),
               (2,["41","42","43","44"],[[0x3b1],[102,105],[0x1d6fc],[101,769]])]
        for page,codes,expected in cases:
            r=audit(data,page,trusted_fixture=True)
            self.assertEqual(r["status"],"MAPPED",r["reason"])
            self.assertEqual([x["source_code_hex"] for x in r["rows"]],codes)
            self.assertEqual([x["unicode_codepoints"] for x in r["rows"]],expected)
            self.assertEqual(r["native_correspondence"],"NOT_EVALUATED")
            # Rawdict expected Unicode established independently in previous audit.
            self.assertTrue(verify(r,data,page,trusted_fixture=True))

    def test_scalar_and_array_ranges(self):
        data=cmap(2,b"1 beginbfrange\n<0001> <0003> <03B1>\nendbfrange\n"
                    b"1 beginbfrange\n<0004> <0005> [<00660069> <D835DEFC>]\nendbfrange")
        self.assertEqual(parse_cmap(data,2),{b"\x00\x01":"α",b"\x00\x02":"β",b"\x00\x03":"γ",
                                             b"\x00\x04":"fi",b"\x00\x05":"𝛼"})

    def test_composite_source_codes(self):
        data=composite(cmap(2,b"3 beginbfchar\n<0001> <03B1>\n<0002> <00660069>\n<0003> <D835DEFC>\nendbfchar"))
        r=audit(data,1,trusted_fixture=True)
        self.assertEqual(r["status"],"MAPPED",r["reason"])
        self.assertEqual([x["source_code_hex"] for x in r["rows"]],["0001","0002","0003"])
        self.assertEqual([x["byte_offset"] for x in r["rows"]],[0,2,4])
        self.assertEqual([x["unicode_codepoints"] for x in r["rows"]],[[0x3b1],[102,105],[0x1d6fc]])
        self.assertTrue(verify(r,data,1,trusted_fixture=True))
        print("G02-05A composite native trace codepoints:",r["native_codepoints"],flush=True)

    def test_missing_mapping_retains_source(self):
        data=composite(cmap(2,b"1 beginbfchar\n<0001> <0041>\nendbfchar"))
        r=audit(data,1,trusted_fixture=True)
        self.assertEqual(r["status"],"UNKNOWN")
        self.assertEqual([x["source_code_hex"] for x in r["rows"]],["0001","0002","0003"])
        self.assertEqual([x["unicode_codepoints"] for x in r["rows"]],[[65],None,None])

    def test_invalid_cmap_rejected(self):
        for body in (
            b"2 beginbfchar\n<0001> <0041>\n<0001> <0042>\nendbfchar",
            b"1 beginbfchar\n<0001> <D800>\nendbfchar",
            b"1 beginbfrange\n<0001> <0002> [<0041>]\nendbfrange",
            b"1 beginbfchar\n<01> <0041>\nendbfchar",
            b"2 beginbfchar\n<0001> <0041>\nendbfchar",
            b"/Other usecmap\n1 beginbfchar\n<0001> <0041>\nendbfchar",
        ):
            with self.subTest(body=body),self.assertRaises(Unsupported):
                parse_cmap(cmap(2,body),2)
        with self.assertRaises(Unsupported):
            parse_cmap(cmap(2,b"1 beginbfchar\n<0001> <0041>\nendbfchar").replace(b"<FFFF>",b"<00FF>"),2)

    def test_incomplete_code_and_tamper(self):
        cm=cmap(2,b"1 beginbfchar\n<0001> <0041>\nendbfchar")
        data=composite(cm,b"0001FF")
        r=audit(data,1,trusted_fixture=True)
        self.assertEqual((r["status"],r["reason"]),("UNSUPPORTED","INCOMPLETE_COMPOSITE_CODE"))
        data=composite(cm,b"0001")
        r=audit(data,1,trusted_fixture=True)
        bad=deepcopy(r)
        bad["rows"][0]["unicode_codepoints"]=[66]
        with self.assertRaises(ValueError):
            verify(bad,data,1,trusted_fixture=True)
        with self.assertRaises(ValueError):
            audit(data,1)


if __name__=="__main__":
    unittest.main()
