"""Independent authored source controls for the observation envelope."""
import json
import unittest
from dataclasses import replace

import pymupdf
from reader.pdf_reader import PDFReader
from verification.native_primitives.inventory import encode
from document.evidence import canonical
from .character_occurrence_audit import CASES, fixture, codepoints
from .character_observation import capture, verify, serialize, strict_detail
from .text_font_audit import authored_pdf


class ObservationTests(unittest.TestCase):
    def test_authored_cases(self):
        for name,content,want_raw,want_trace,crop,unknown in CASES:
            with self.subTest(case=name):
                data=fixture(content,crop,unknown)
                record=capture(data,1)
                with pymupdf.open(stream=data,filetype="pdf") as doc:
                    p=doc[0]
                    self.assertEqual(record.rawdict_json,canonical(encode(PDFReader._detail(p))))
                    self.assertEqual(record.strict_rawdict_json,canonical(encode(strict_detail(p))))
                    self.assertEqual(record.texttrace_json,canonical(encode(p.get_texttrace())))
                trace=json.loads(record.texttrace_json)
                expected_refs=[(si,ci,c[0],c[1]) for si,s in enumerate(trace)
                               for ci,c in enumerate(s["chars"])]
                self.assertEqual([(r.span_index,r.char_index,r.codepoint,r.glyph_id)
                                  for r in record.trace_refs],expected_refs)
                if not unknown:
                    self.assertCountEqual([r.codepoint for r in record.trace_refs],map(ord,want_trace))
                else:
                    self.assertEqual([r.mapping_status for r in record.trace_refs],["REPLACEMENT_OR_LITERAL"])
                    self.assertEqual(codepoints(json.loads(record.rawdict_json)),[65])
                self.assertTrue(verify(record,data,1))
                self.assertEqual(serialize(record),canonical(json.loads(serialize(record))))

    def test_overprint_preserved_without_merging_channels(self):
        data=fixture(CASES[1][1],False,False)
        r=capture(data,1)
        self.assertEqual(len(r.trace_refs),2)
        self.assertNotEqual((r.trace_refs[0].span_index,r.trace_refs[0].char_index),
                            (r.trace_refs[1].span_index,r.trace_refs[1].char_index))
        self.assertEqual(codepoints(json.loads(r.rawdict_json)),[88])

    def test_fill_stroke_not_source_occurrence_claim(self):
        data=fixture(b"BT /F1 12 Tf 2 Tr 1 0 0 1 30 240 Tm (X) Tj ET",False,False)
        r=capture(data,1)
        trace=json.loads(r.texttrace_json)
        self.assertEqual({s["type"] for s in trace},{0,1})
        self.assertEqual([ref.codepoint for ref in r.trace_refs],[88,88])
        self.assertEqual(codepoints(json.loads(r.rawdict_json)),[88])

    def test_page_identity_and_tamper(self):
        data=authored_pdf()
        a,b=capture(data,1),capture(data,2)
        self.assertEqual(a.source_sha256,b.source_sha256)
        self.assertNotEqual(a.page_number,b.page_number)
        self.assertTrue(verify(a,data,1))
        for bad in (replace(a,trace_refs=()),replace(a,texttrace_json="[]"),
                    replace(a,source_sha256="0"*64),replace(a,page_number=2)):
            with self.assertRaises(ValueError):
                verify(bad,data,1)
        with self.assertRaises(ValueError):
            verify(a,data,2)
        with self.assertRaises(ValueError):
            capture(data,0)

    def test_literal_replacement_character_is_not_certified_unmapped(self):
        from .text_font_audit import CMAP
        from .page_extraction_audit import pdf
        from .text_font_audit import stream
        cmap=CMAP.replace(b"<03B1>",b"<FFFD>")
        data=pdf([b"<< /Type /Catalog /Pages 2 0 R >>",
                  b"<< /Type /Pages /Count 1 /Kids [4 0 R] >>",
                  b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding /ToUnicode 6 0 R >>",
                  b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
                  stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (A) Tj ET"),stream(cmap)])
        record=capture(data,1)
        self.assertEqual([r.codepoint for r in record.trace_refs],[65533])
        self.assertEqual([r.mapping_status for r in record.trace_refs],["REPLACEMENT_OR_LITERAL"])


if __name__=="__main__":
    unittest.main()
