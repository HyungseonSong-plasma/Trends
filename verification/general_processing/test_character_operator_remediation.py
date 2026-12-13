"""Authored controls for legal graphics state within a text object."""
import sys
import unittest

from reader.native_character_streams import capture_stream_operands,verify,operations
from reader.native_character_mapping import capture_mapping
from reader.native_character_transport import Unsupported
from .test_character_stream_inventory import fixture
from .text_font_audit import stream


class OperatorRemediationTests(unittest.TestCase):
    def test_precise_unsupported_operator(self):
        with self.assertRaisesRegex(Unsupported,"UNSUPPORTED_NORMALIZED_OPERATOR:BDC"):
            operations(b"/Span /Props BDC")
        with self.assertRaisesRegex(Unsupported,"OPERAND_ARITY:rg"):
            operations(b"0 1 rg")

    def test_legal_color_and_graphics_state_inside_bt(self):
        data=fixture(b"5 0 R",[stream(
            b"BT /F1 12 Tf 1 0 0 1 30 240 Tm 1 w 1 J 0 j 10 M [] 0 d "
            b"/RelativeColorimetric ri 1 0 0 rg (A) Tj 0 g (B) Tj "
            b"/DeviceRGB cs 0 0 1 scn (C) Tj /DeviceGray CS 0 SC (D) Tj ET")])
        r=capture_stream_operands(data,1)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual([x["string_hex"] for x in r["rows"]],["41","42","43","44"])
        self.assertEqual([x["font"] for x in r["rows"]],[[3,0]]*4)
        self.assertTrue(verify(r,data,1))
        mapping=capture_mapping(data,1)
        self.assertEqual(mapping["mapping_status"],"MAPPED",mapping["reason"])
        self.assertEqual([c["unicode_codepoints"] for o in mapping["operands"] for c in o["codes"]],
                         [[65],[66],[67],[68]])

    def test_extgstate_font_and_restore(self):
        data=fixture(b"5 0 R",[
            stream(b"BT /F1 12 Tf (A) Tj /GS gs (B) Tj ET q BT /F1 12 Tf (C) Tj ET Q BT (D) Tj ET"),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"],
            b"/Font << /F1 3 0 R >> /ExtGState << /GS << /Type /ExtGState /Font [6 0 R 12] /ca .5 /SMask /None >> >>")
        r=capture_stream_operands(data,1)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual([x["string_hex"] for x in r["rows"]],["41","42","43","44"])
        self.assertEqual([x["font"] for x in r["rows"]],[[3,0],[6,0],[3,0],[6,0]])
        self.assertEqual(r["rows"][1]["font_resource"],"@ExtGState/GS")

    def test_forbidden_graphics_and_unresolved_resource(self):
        cases=[
            (b"BT /F1 12 Tf (A) Tj 0 0 m 1 1 l S ET",b"/Font << /F1 3 0 R >>"),
            (b"BT /F1 12 Tf (A) Tj /Missing gs (B) Tj ET",b"/Font << /F1 3 0 R >>"),
            (b"BT /F1 12 Tf (A) Tj /Pattern cs (B) Tj ET",b"/Font << /F1 3 0 R >>"),
            (b"BT /F1 12 Tf (A) Tj ET /Span BMC EMC",b"/Font << /F1 3 0 R >>"),
        ]
        for content,res in cases:
            with self.subTest(content=content):
                r=capture_stream_operands(fixture(b"5 0 R",[stream(content)],res),1)
                self.assertEqual(r["status"],"UNSUPPORTED",r)
                self.assertTrue(r["reason"])
                self.assertEqual((r["rows"],r["streams"],r["image_invocations"]),([],[],[]))


if __name__=="__main__":
    unittest.main()
