"""Independent authored product extended-stream controls."""
import hashlib
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from reader.native_character_streams import capture_stream_operands,verify
from reader.native_character_transport import capture_operands
from reader.pdf_reader import PDFReader
from core.character_observation_service import CharacterObservationService
from core.ingestion_service import IngestionService
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from .test_character_stream_inventory import fixture,form
from .text_font_audit import stream,CMAP


def extract(data):
    r=capture_stream_operands(data,1)
    return r


def strings(r):
    return [x["string_hex"] for x in r["rows"]]


@unittest.skipUnless(sys.platform=="linux","Linux worker required")
class ProductStreamTests(unittest.TestCase):
    def test_array_and_repeated_stream(self):
        data=fixture(b"[5 0 R 6 0 R 7 0 R 7 0 R]",[
            stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (A) Tj"),
            stream(b"(B) Tj ET"),
            stream(b"BT 1 0 0 1 30 200 Tm (C) Tj ET")])
        r=extract(data)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual(strings(r),["41","42","43","43"])
        self.assertEqual([(x["slot"],x["stream"]) for x in r["rows"]],
                         [(0,[5,0]),(1,[6,0]),(2,[7,0]),(3,[7,0])])
        self.assertEqual([x["font"] for x in r["rows"]],[[3,0]]*4)
        self.assertTrue(verify(r,data,1))
        self.assertEqual(capture_operands(data,1)["status"],"UNSUPPORTED")

    def test_nested_reused_form_shadowed_font(self):
        data=fixture(b"5 0 R",[
            stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (A) Tj ET /Outer Do /Outer Do BT (D) Tj ET"),
            form(b"BT /F1 12 Tf 1 0 0 1 30 180 Tm (A) Tj ET /Inner Do",
                 b"/Resources << /Font << /F1 8 0 R >> /XObject << /Inner 7 0 R >> >>"),
            form(b"BT /F1 12 Tf 1 0 0 1 30 120 Tm (B) Tj ET",
                 b"/Resources << /Font << /F1 3 0 R >> >>"),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding /ToUnicode 9 0 R >>",
            stream(CMAP)],b"/Font << /F1 3 0 R >> /XObject << /Outer 6 0 R >>")
        r=extract(data)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual(strings(r),["41","41","42","41","42","44"])
        self.assertEqual([x["font"] for x in r["rows"]],[[3,0],[8,0],[3,0],[8,0],[3,0],[3,0]])
        paths=[x["path"] for x in r["rows"]]
        self.assertEqual([len(p) for p in paths],[0,1,2,1,2,0])
        self.assertEqual(paths[2][1]["object"],[7,0])
        self.assertNotEqual(paths[2],paths[4])
        self.assertEqual(r["unicode_mapping"],"NOT_EVALUATED")
        self.assertTrue(verify(r,data,1))

    def test_graphics_and_image(self):
        image=b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n\xff\nendstream"
        data=fixture(b"5 0 R",[
            stream(b"q 1 0 0 1 10 10 cm 0 0 20 20 re S /Im Do Q BT /F1 12 Tf (A) Tj ET"),
            image],b"/Font << /F1 3 0 R >> /XObject << /Im 6 0 R >>")
        r=extract(data)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual(strings(r),["41"])
        self.assertEqual(len(r["image_invocations"]),1)
        self.assertEqual(r["image_invocations"][0]["path"][-1]["object"],[6,0])

    def test_graphics_state_and_form_resource_fallback(self):
        data=fixture(b"5 0 R",[
            stream(b"BT /F1 12 Tf 3 Tr (A) Tj ET q BT 0 Tr (B) Tj ET /Inherited Do Q BT (D) Tj ET"),
            form(b"BT /F1 12 Tf (C) Tj ET")],
            b"/Font << /F1 3 0 R >> /XObject << /Inherited 6 0 R >>")
        r=extract(data)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual(strings(r),["41","42","43","44"])
        self.assertEqual([x["render_mode"] for x in r["rows"]],[3,0,0,3])

    def test_reject_no_partial_rows(self):
        cases=[
            (b"BT /F1 12 Tf (A) Tj ET /Loop Do",
             [form(b"/Loop Do",b"/Resources << /XObject << /Loop 6 0 R >> >>")],
             b"/Font << /F1 3 0 R >> /XObject << /Loop 6 0 R >>"),
            (b"BT /F1 12 Tf (A) Tj ET /Span BMC EMC",[],b"/Font << /F1 3 0 R >>"),
            (b"BT /F1 12 Tf (A) Tj ZZ (B) Tj ET",[],b"/Font << /F1 3 0 R >>")]
        for content,extra,res in cases:
            with self.subTest(content=content):
                r=extract(fixture(b"5 0 R",[stream(content),*extra],res))
                self.assertEqual(r["status"],"UNSUPPORTED",r)
                self.assertTrue(r["reason"])
                self.assertEqual((r["rows"],r["streams"],r["image_invocations"]),([],[],[]))

    def test_large_source_and_existing_run(self):
        data=fixture(b"5 0 R",[stream(b"BT /F1 12 Tf (A) Tj ET"),stream(b" "* (3*1024*1024))])
        self.assertGreater(len(data),2*1024*1024)
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/"input.pdf"
            p.write_bytes(data)
            store=LocalSourceStore(root/"sources")
            repo=SQLiteRepository(root/"db.sqlite")
            run=IngestionService(store,repo,PDFReader()).ingest(p)["run_id"]
            before=repo.read_pages(run)
            svc=CharacterObservationService(store,repo)
            r=svc.read_source_operands_extended(run,1)
            self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
            self.assertEqual(strings(r),["41"])
            self.assertEqual(r["source_sha256"],hashlib.sha256(data).hexdigest())
            self.assertEqual(svc.read_source_operands(run,1)["reason"],"SOURCE_LIMIT")
            self.assertEqual(repo.read_pages(run),before)


if __name__=="__main__":
    unittest.main()
