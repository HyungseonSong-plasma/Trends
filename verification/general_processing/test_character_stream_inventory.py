"""Authored stream-array and nested Form source-occurrence controls."""
import unittest
from copy import deepcopy
from .page_extraction_audit import pdf
from .text_font_audit import stream,CMAP
from .character_stream_inventory import walk,verify
from .character_observation import capture


FONT=b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"


def form(data,resources=b""):
    return (b"<< /Type /XObject /Subtype /Form /BBox [0 0 300 300] "+resources+
            b" /Length "+str(len(data)).encode()+b" >>\nstream\n"+data+b"\nendstream")


def fixture(contents,extra,resources=b"/Font << /F1 3 0 R >>"):
    return pdf([b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Count 1 /Kids [4 0 R] >>",FONT,
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << "+
                resources+b" >> /Contents "+contents+b" >>",*extra])


def extract(data):
    return walk(data,1,trusted_fixture=True)


def codes(record):
    return [r["source_code_hex"] for r in record["occurrences"]]


class StreamInventoryTests(unittest.TestCase):
    def test_array_state_and_repeated_stream(self):
        data=fixture(b"[5 0 R 6 0 R 7 0 R 7 0 R]",[
            stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (A) Tj"),
            stream(b"(B) Tj ET"),
            stream(b"BT 1 0 0 1 30 200 Tm (C) Tj ET")])
        r=extract(data)
        self.assertEqual(r["status"],"PASS",r["reason"])
        self.assertEqual(codes(r),["41","42","43","43"])
        self.assertEqual([(x["slot"],x["stream"],x["operator_index"]) for x in r["occurrences"]],
                         [(0,[5,0],3),(1,[6,0],0),(2,[7,0],2),(3,[7,0],2)])
        self.assertEqual([v["stream"] for v in r["streams"]],[[5,0],[6,0],[7,0],[7,0]])
        self.assertEqual([x["unicode_codepoints"] for x in r["occurrences"]],[[65],[66],[67],[67]])
        self.assertTrue(verify(r,data,1,trusted_fixture=True))

    def test_nested_repeated_form_and_shadowed_font(self):
        data=fixture(b"5 0 R",[
            stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (A) Tj ET /Outer Do /Outer Do BT (D) Tj ET"),
            form(b"BT /F1 12 Tf 1 0 0 1 30 180 Tm (A) Tj ET /Inner Do",
                 b"/Resources << /Font << /F1 8 0 R >> /XObject << /Inner 7 0 R >> >>"),
            form(b"BT /F1 12 Tf 1 0 0 1 30 120 Tm (B) Tj ET",
                 b"/Resources << /Font << /F1 3 0 R >> >>"),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding /ToUnicode 9 0 R >>",
            stream(CMAP)],b"/Font << /F1 3 0 R >> /XObject << /Outer 6 0 R >>")
        r=extract(data)
        self.assertEqual(r["status"],"PASS",r["reason"])
        self.assertEqual(codes(r),["41","41","42","41","42","44"])
        self.assertEqual([x["font"] for x in r["occurrences"]],[[3,0],[8,0],[3,0],[8,0],[3,0],[3,0]])
        self.assertEqual([x["unicode_codepoints"] for x in r["occurrences"]],[[65],[945],[66],[945],[66],[68]])
        paths=[x["path"] for x in r["occurrences"]]
        self.assertEqual([len(p) for p in paths],[0,1,2,1,2,0])
        self.assertEqual([paths[i][0]["operator_index"] for i in (1,2,3,4)],[5,5,6,6])
        self.assertEqual(paths[2][1]["form"],[7,0])
        self.assertEqual(paths[4][1]["form"],[7,0])
        self.assertNotEqual(paths[2],paths[4])
        self.assertTrue(verify(r,data,1,trusted_fixture=True))

    def test_resource_inheritance_and_graphics_state(self):
        data=fixture(b"5 0 R",[
            stream(b"BT /F1 12 Tf 3 Tr (A) Tj ET q BT 0 Tr (B) Tj ET /Inherited Do Q BT (D) Tj ET"),
            form(b"BT /F1 12 Tf (C) Tj ET")],
            b"/Font << /F1 3 0 R >> /XObject << /Inherited 6 0 R >>")
        r=extract(data)
        self.assertEqual(r["status"],"PASS",r["reason"])
        self.assertEqual(codes(r),["41","42","43","44"])
        self.assertEqual([x["render_mode"] for x in r["occurrences"]],[3,0,0,3])
        self.assertEqual([x["font"] for x in r["occurrences"]],[[3,0]]*4)

    def test_negative_controls(self):
        for content,reason in ((b"BT /F1 12 Tf (A) Tj ET /Missing Do","UNKNOWN_FORM"),
                               (b"BT /F1 12 Tf (A) Tj ET q","UNBALANCED_PAGE_STATE"),
                               (b"BT /F1 12 Tf (A) Tj ET /Span BMC EMC","UNSUPPORTED_OPERATOR:BMC"),
                               (b"BT /F1 12 Tf (A) Tj ET /Loop Do","FORM_CYCLE")):
            data=fixture(b"5 0 R",[stream(content),
                        form(b"/Loop Do",b"/Resources << /XObject << /Loop 6 0 R >> >>")],
                        b"/Font << /F1 3 0 R >> /XObject << /Loop 6 0 R >>")
            r=extract(data)
            self.assertEqual((r["status"],r["reason"],r["occurrences"],r["streams"]),
                             ("UNSUPPORTED",reason,[],[]))

    def test_integrity(self):
        data=fixture(b"5 0 R",[stream(b"BT /F1 12 Tf (A) Tj ET")])
        r=extract(data)
        self.assertEqual(r["status"],"PASS")
        bad=deepcopy(r)
        bad["occurrences"][0]["slot"]=1
        with self.assertRaises(ValueError):
            verify(bad,data,1,trusted_fixture=True)
        with self.assertRaises(ValueError):
            walk(data,1)


if __name__=="__main__":
    unittest.main()
