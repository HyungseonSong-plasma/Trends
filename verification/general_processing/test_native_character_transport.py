"""Native normalized operand transport: exact authored bytes and rejection."""
import base64
import hashlib
import unittest
from copy import deepcopy

import pymupdf
from .native_character_transport import audit,verify,decode_normalized,Unsupported
from .native_character_parser_probe import show_strings
from .character_occurrence_audit import CASES,fixture
from .test_character_stream_inventory import fixture as stream_fixture,form
from .text_font_audit import stream


def extract(data):
    return audit(data,1,trusted_fixture=True)


def flatten(rows):
    return [(row["operator"],row["operand_index"],bytes.fromhex(row["string_hex"])) for row in rows]


class NativeTransportTests(unittest.TestCase):
    def test_exact_binary_operands(self):
        content=br"""BT /F1 12 Tf <41004280e9> Tj [(A\050\051\\) 0 <80e9>] TJ (A) ' 0 0 <00FF> " ET"""
        expected=[("Tj",0,b"A\x00B\x80\xe9"),("TJ",0,b"A()\\"),
                  ("TJ",2,b"\x80\xe9"),("'",0,b"A"),('"',2,b"\x00\xff")]
        data=fixture(content,False,False)
        r=extract(data)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual(flatten(r["rows"]),expected)
        self.assertEqual(r["source_sha256"],hashlib.sha256(data).hexdigest())
        self.assertEqual(r["stream"],{"xref":5,"generation":0,"decoded_sha256":hashlib.sha256(content).hexdigest()})
        self.assertEqual([x["byte_count"] for x in r["rows"]],[5,4,2,1,2])
        self.assertEqual([x["normalized_operator_index"] for x in r["rows"]],[2,3,3,4,5])
        self.assertNotEqual(base64.b64decode(r["normalized_b64"]),content)
        self.assertEqual(r["original_operator_identity"],"NOT_EVALUATED")
        self.assertTrue(verify(r,data,1,trusted_fixture=True))

    def test_prior_source_oracles(self):
        for name,content,_,_,crop,unknown in CASES:
            with self.subTest(name=name):
                r=extract(fixture(content,crop,unknown))
                self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
                expected=[(op.decode("ascii"),i,raw) for op,parts in show_strings(content) for i,raw in parts]
                self.assertEqual(flatten(r["rows"]),expected)

    def test_reject_partial_recovery_and_unsupported_structures(self):
        malformed=fixture(b"BT /F1 12 Tf (A) Tj ZZ (B) Tj ET",False,False)
        r=extract(malformed)
        self.assertEqual((r["status"],r["reason"],r["rows"]),("UNSUPPORTED","NATIVE_PROCESSOR_ERROR",[]))
        array=stream_fixture(b"[5 0 R 6 0 R]",[stream(b"BT /F1 12 Tf (A) Tj"),stream(b"(B) Tj ET")])
        r=extract(array)
        self.assertEqual((r["status"],r["reason"],r["rows"]),("UNSUPPORTED","SINGLE_STREAM_REQUIRED",[]))
        with_form=stream_fixture(b"5 0 R",[stream(b"BT /F1 12 Tf (A) Tj ET /Outer Do"),
            form(b"BT /F1 12 Tf (B) Tj ET",b"/Resources << /Font << /F1 3 0 R >> >>")],
            b"/Font << /F1 3 0 R >> /XObject << /Outer 6 0 R >>")
        r=extract(with_form)
        self.assertEqual(r["status"],"UNSUPPORTED")
        self.assertEqual(r["rows"],[])

    def test_strict_normalized_decoder(self):
        for bad in (b"BT/F1 12 Tf<0>Tj ET",b"BT/F1 12 Tf(A)Tj",
                    b"BT/F1 12 Tf[(A)[(B)]]TJ ET",
                    b"BT/F1 12 Tf(A)Tj 99 ET",
                    b"BT/F1 12 Tf(A)Tj ET /X Do",
                    b"BT/F1 12 Tf[(A)/Name]TJ ET",
                    b"BT/F1 12 Tf(A)Tj ET (extra)"):
            with self.subTest(bad=bad),self.assertRaises(Unsupported):
                decode_normalized(bad)
        self.assertEqual(flatten(decode_normalized(br"BT/F1 12 Tf(A\(\)\\)Tj ET")),[("Tj",0,b"A()\\")])

    def test_object_accessor_is_not_binary_safe(self):
        m=pymupdf.mupdf
        buf=m.fz_new_buffer_from_copied_data(b"[<41004280e9>]")
        stm=m.fz_open_buffer(buf)
        lex=m.PdfLexbuf(256)
        self.assertEqual(m.pdf_lex(stm,lex),m.PDF_TOK_OPEN_ARRAY)
        with pymupdf.open() as doc:
            doc.new_page()
            pdf=m.pdf_document_from_fz_document(doc.this)
            arr=m.pdf_parse_array(pdf,stm,lex)
            obj=m.pdf_array_get(arr,0)
            self.assertEqual(m.pdf_to_str_len(obj),5)
            self.assertEqual(m.pdf_to_string(obj),("A",5))
        print("NATIVE_OBJECT_ACCESSOR_DISQUALIFIED: length 5, returned string length 1",flush=True)

    def test_tamper_and_trust(self):
        data=fixture(CASES[0][1],False,False)
        r=extract(data)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH")
        bad=deepcopy(r)
        bad["rows"][0]["string_hex"]="FFFF"
        with self.assertRaises(ValueError):
            verify(bad,data,1,trusted_fixture=True)
        with self.assertRaises(ValueError):
            audit(data)


if __name__=="__main__":
    unittest.main()
