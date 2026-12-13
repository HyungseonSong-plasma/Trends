"""Independent authored mixed-width Encoding CMap and ToUnicode oracles."""
import sys
import unittest
from copy import deepcopy

from reader.native_character_mapping import capture_mapping,verify,_encoding,parse_cmap
from reader.native_character_transport import Unsupported
from .text_font_audit import CMAP,stream
from .page_extraction_audit import pdf

SPACES=b"4 begincodespacerange\n<00> <7F>\n<8100> <81FF>\n<900000> <90FFFF>\n<A0000000> <A0FFFFFF>\nendcodespacerange\n"
CID=b"2 begincidchar\n<41> 1\n<A0000003> 5\nendcidchar\n1 begincidrange\n<8101> <8102> 2\nendcidrange\n1 begincidchar\n<900002> 4\nendcidchar"
UNI=b"3 beginbfchar\n<41> <0041>\n<900002> <D835DEFC>\n<A0000003> <00650301>\nendbfchar\n1 beginbfrange\n<8101> <8102> [<03B1> <00660069>]\nendbfrange"


def cm(body,spaces=SPACES,encoding=False):
    header=CMAP[:CMAP.index(b"1 begincodespacerange")]
    if encoding:
        header=header.replace(b"(UCS)",b"(Identity)").replace(b"/CMapType 2",b"/CMapType 1")
    return header+spaces+body+b"\n"+CMAP[CMAP.index(b"endcmap"):]


def fixture(raw=b"4181018102900002A0000003",encoding=None,unicode=None):
    return pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [4 0 R] >>",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /Helvetica /Encoding 9 0 R /DescendantFonts [6 0 R] /ToUnicode 8 0 R >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
        stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm <"+raw+b"> Tj ET"),
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Helvetica /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor 7 0 R /DW 600 /CIDToGIDMap /Identity >>",
        b"<< /Type /FontDescriptor /FontName /Helvetica /Flags 32 /FontBBox [-200 -250 1000 900] /ItalicAngle 0 /Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 >>",
        stream(cm(UNI) if unicode is None else unicode),
        stream(cm(CID,encoding=True) if encoding is None else encoding)
    ])


def codes(r):
    return [c for o in r["operands"] for c in o["codes"]]


class VariableMappingTests(unittest.TestCase):
    def test_declared_grammar_and_cid_ranges(self):
        spaces,table=_encoding(cm(CID,encoding=True))
        self.assertEqual(table,{b"A":1,b"\x81\x01":2,b"\x81\x02":3,b"\x90\x00\x02":4,b"\xa0\x00\x00\x03":5})
        u=parse_cmap(cm(UNI),None,expected_spaces=spaces)
        self.assertEqual(list(sorted(u.items())),[(b"A","A"),(b"\x81\x01","α"),(b"\x81\x02","fi"),
                                                (b"\x90\x00\x02","𝛼"),(b"\xa0\x00\x00\x03","e\u0301")])

    def test_ambiguous_or_invalid_grammar(self):
        for bad in (
            b"2 begincodespacerange\n<00> <FF>\n<8100> <81FF>\nendcodespacerange\n",
            b"2 begincodespacerange\n<8100> <81FF>\n<8180> <81FF>\nendcodespacerange\n",
            b"1 begincodespacerange\n<8140> <9FFC>\nendcodespacerange\n",
        ):
            with self.subTest(bad=bad),self.assertRaises(Unsupported):
                _encoding(cm(b"1 begincidchar\n<8101> 1\nendcidchar",bad,True))
        with self.assertRaises(Unsupported):
            _encoding(cm(CID+b"\n1 begincidchar\n<41> 6\nendcidchar",encoding=True))
        spaces,_=_encoding(cm(CID,encoding=True))
        with self.assertRaises(Unsupported):
            parse_cmap(cm(b"1 beginbfchar\n<41> <0041>\nendbfchar",
                          b"1 begincodespacerange\n<00> <7F>\nendcodespacerange\n"),None,expected_spaces=spaces)

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_mixed_width_product(self):
        data=fixture()
        r=capture_mapping(data,1)
        self.assertEqual((r["status"],r["mapping_status"]),("OBSERVED","MAPPED"),r)
        self.assertEqual([(c["byte_offset"],c["source_code_hex"],c["cid"],c["unicode_codepoints"]) for c in codes(r)],
                         [(0,"41",1,[65]),(1,"8101",2,[945]),(3,"8102",3,[102,105]),
                          (5,"900002",4,[120572]),(8,"A0000003",5,[101,769])])
        self.assertEqual(r["fonts"][0]["code_width"],None)
        import base64
        self.assertEqual(base64.b64decode(r["fonts"][0]["cmap"]["encoding"]["decoded_b64"]),cm(CID,encoding=True))
        self.assertEqual(r["operands"][0]["string_hex"],"4181018102900002A0000003")
        self.assertTrue(verify(r,data,1))
        bad=deepcopy(r)
        bad["operands"][0]["codes"][1]["cid"]=99
        with self.assertRaises(ValueError):
            verify(bad,data,1)

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_missing_unicode_not_missing_code(self):
        r=capture_mapping(fixture(unicode=cm(b"1 beginbfchar\n<41> <0041>\nendbfchar")),1)
        self.assertEqual(r["mapping_status"],"UNKNOWN",r)
        self.assertEqual([c["unicode_codepoints"] for c in codes(r)],[[65],None,None,None,None])
        self.assertEqual([c["cid"] for c in codes(r)],[1,2,3,4,5])

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_incomplete_and_missing_cid_preserve_whole_operand(self):
        for raw,reason in ((b"4181","INCOMPLETE_OR_INVALID_SOURCE_CODE"),
                           (b"418103","SOURCE_CODE_NOT_IN_ENCODING")):
            with self.subTest(raw=raw):
                r=capture_mapping(fixture(raw),1)
                self.assertEqual((r["status"],r["mapping_status"]),("OBSERVED","UNSUPPORTED"),r)
                self.assertEqual(r["operands"][0]["reason"],reason)
                self.assertEqual(r["operands"][0]["string_hex"],raw.decode())
                self.assertEqual(codes(r),[])

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_inconsistent_codespace_and_undeclared_unicode(self):
        for unicode in (
            cm(b"1 beginbfchar\n<41> <0041>\nendbfchar",b"1 begincodespacerange\n<00> <7F>\nendcodespacerange\n"),
            cm(UNI+b"\n1 beginbfchar\n<8103> <0042>\nendbfchar"),
        ):
            r=capture_mapping(fixture(unicode=unicode),1)
            self.assertEqual(r["mapping_status"],"UNSUPPORTED",r)
            self.assertEqual(r["operands"][0]["string_hex"],"4181018102900002A0000003")
            self.assertEqual(codes(r),[])


if __name__=="__main__":
    unittest.main()
