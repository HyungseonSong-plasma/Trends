"""Authored controls for font-declared mapping independent of rendering encoding."""
import unittest
from reader.native_character_mapping import capture_mapping,parse_cmap
from reader.native_character_transport import Unsupported
from .test_declared_character_mapping import cmap
from .page_extraction_audit import pdf
from .text_font_audit import stream


def fixture(font,raw=b"414243",mapping=None):
    objects=[
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [4 0 R] >>",
        font,
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
        stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm <"+raw+b"> Tj ET")
    ]
    if mapping is not None:
        objects.append(stream(mapping))
    return pdf(objects)


def codes(r):
    return [c["unicode_codepoints"] for o in r["operands"] for c in o["codes"]]


class ArchitectureMappingTests(unittest.TestCase):
    def test_tounicode_precedes_custom_encoding(self):
        cm=cmap(1,b"3 beginbfchar\n<41> <03B1>\n<42> <00660069>\n<43> <D835DEFC>\nendbfchar")
        font=b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << /BaseEncoding /WinAnsiEncoding /Differences [65 /A /B /C] >> /ToUnicode 6 0 R >>"
        r=capture_mapping(fixture(font,mapping=cm),1)
        self.assertEqual(r["mapping_status"],"MAPPED",r["reason"])
        self.assertEqual(codes(r),[[945],[102,105],[120572]])
        self.assertEqual(r["fonts"][0]["mapping_method"],"EXPLICIT_TOUNICODE")

    def test_tounicode_without_encoding(self):
        cm=cmap(1,b"3 beginbfchar\n<41> <0041>\n<42> <0042>\n<43> <0043>\nendbfchar")
        font=b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>"
        r=capture_mapping(fixture(font,mapping=cm),1)
        self.assertEqual(r["mapping_status"],"MAPPED",r["reason"])
        self.assertEqual(codes(r),[[65],[66],[67]])

    def test_explicit_differences_and_no_invented_base(self):
        font=b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << /Differences [65 /alpha /fi] >> >>"
        r=capture_mapping(fixture(font),1)
        self.assertEqual(r["mapping_status"],"UNKNOWN",r["reason"])
        self.assertEqual(codes(r),[[945],[64257],None])
        self.assertEqual(r["fonts"][0]["mapping_method"],"DECLARED_ENCODING_SUBSET")

    def test_unknown_glyph_remains_unsupported(self):
        font=b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << /BaseEncoding /WinAnsiEncoding /Differences [65 /NotARealGlyphName] >> >>"
        r=capture_mapping(fixture(font),1)
        self.assertEqual(r["mapping_status"],"UNSUPPORTED",r["reason"])
        self.assertEqual(codes(r),[])
        self.assertEqual(r["operands"][0]["string_hex"],"414243")

    def test_cmap_layout_not_line_based(self):
        data=cmap(1,b"1 beginbfrange\n<41>\n<43> [<0041>\n<00660069>\n<D835DEFC>]\nendbfrange")
        data=data.replace(b"12 dict",b"10 dict").replace(b"<00> <FF>",b"<41> <43>")
        data=b"% comment\n"+data.replace(b"<0041>\n",b"<0041> % comment\n")
        self.assertEqual(parse_cmap(data,1,simple_subset=True),
                         {b"A":"A",b"B":"fi",b"C":"\U0001d6fc"})
        with self.assertRaises(Unsupported):
            parse_cmap(data,2,simple_subset=True)

    def test_type3_explicit_unicode(self):
        cm=cmap(1,b"1 beginbfchar\n<41> <03B1>\nendbfchar")
        data=pdf([
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Count 1 /Kids [4 0 R] >>",
            b"<< /Type /Font /Subtype /Type3 /Name /F1 /FontBBox [0 0 500 500] /FontMatrix [.001 0 0 .001 0 0] /CharProcs << /A 7 0 R >> /Encoding << /Differences [65 /A] >> /FirstChar 65 /LastChar 65 /Widths [500] /Resources << >> /ToUnicode 6 0 R >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
            stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (A) Tj ET"),
            stream(cm),stream(b"500 0 d0 0 0 500 500 re f")])
        r=capture_mapping(data,1)
        self.assertEqual(r["mapping_status"],"MAPPED",r["reason"])
        self.assertEqual(codes(r),[[945]])


if __name__=="__main__":
    unittest.main()
