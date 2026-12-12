"""Product declared mapping tests with independently authored codepoint oracles."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from reader.native_character_mapping import capture_mapping,verify
from reader.pdf_reader import PDFReader
from core.character_observation_service import CharacterObservationService
from core.ingestion_service import IngestionService
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from .test_declared_character_mapping import cmap,composite
from .test_character_stream_inventory import fixture,form
from .text_font_audit import authored_pdf,CMAP,stream


def codes(r):
    return [c for o in r["operands"] for c in o["codes"]]


@unittest.skipUnless(sys.platform=="linux","Linux worker required")
class ProductMappingTests(unittest.TestCase):
    def test_simple_fonts(self):
        data=authored_pdf()
        for page,expected in [(1,[("41",[65]),("80",[8364]),("E9",[233])]),
                              (2,[("41",[945]),("42",[102,105]),("43",[120572]),("44",[101,769])])]:
            r=capture_mapping(data,page)
            self.assertEqual((r["status"],r["mapping_status"]),("OBSERVED","MAPPED"),r)
            self.assertEqual([(c["source_code_hex"],c["unicode_codepoints"]) for c in codes(r)],expected)
            self.assertEqual(r["native_correspondence"],"NOT_EVALUATED")
            self.assertTrue(verify(r,data,page))

    def test_composite_ranges_and_exact_partition(self):
        cm=cmap(2,b"1 beginbfrange\n<0001> <0002> [<03B1> <00660069>]\nendbfrange\n"
                  b"1 beginbfchar\n<0003> <D835DEFC>\nendbfchar")
        data=composite(cm)
        r=capture_mapping(data,1)
        self.assertEqual((r["status"],r["mapping_status"]),("OBSERVED","MAPPED"),r)
        self.assertEqual([(c["byte_offset"],c["source_code_hex"],c["unicode_codepoints"]) for c in codes(r)],
                         [(0,"0001",[945]),(2,"0002",[102,105]),(4,"0003",[120572])])
        self.assertEqual(r["operands"][0]["string_hex"],"000100020003")
        self.assertEqual(r["fonts"][0]["cmap"]["xref"],8)
        import base64
        self.assertEqual(base64.b64decode(r["fonts"][0]["cmap"]["decoded_b64"]),cm)

    def test_nested_font_shadowing(self):
        data=fixture(b"5 0 R",[
            stream(b"BT /F1 12 Tf (A) Tj ET /Outer Do /Outer Do BT (D) Tj ET"),
            form(b"BT /F1 12 Tf (A) Tj ET /Inner Do",
                 b"/Resources << /Font << /F1 8 0 R >> /XObject << /Inner 7 0 R >> >>"),
            form(b"BT /F1 12 Tf (B) Tj ET",b"/Resources << /Font << /F1 3 0 R >> >>"),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding /ToUnicode 9 0 R >>",
            stream(CMAP)],b"/Font << /F1 3 0 R >> /XObject << /Outer 6 0 R >>")
        r=capture_mapping(data,1)
        self.assertEqual(r["mapping_status"],"MAPPED",r)
        self.assertEqual([c["unicode_codepoints"] for c in codes(r)],[[65],[945],[66],[945],[66],[68]])
        self.assertEqual([o["font"] for o in r["operands"]],[[3,0],[8,0],[3,0],[8,0],[3,0],[3,0]])
        self.assertEqual([o["transport_row"] for o in r["operands"]],list(range(6)))

    def test_missing_and_invalid_mapping(self):
        cm=cmap(2,b"1 beginbfchar\n<0001> <0041>\nendbfchar")
        r=capture_mapping(composite(cm),1)
        self.assertEqual(r["mapping_status"],"UNKNOWN",r)
        self.assertEqual([c["unicode_codepoints"] for c in codes(r)],[[65],None,None])
        self.assertEqual([c["source_code_hex"] for c in codes(r)],["0001","0002","0003"])
        duplicate=cmap(2,b"2 beginbfchar\n<0001> <0041>\n<0001> <0042>\nendbfchar")
        r=capture_mapping(composite(duplicate),1)
        self.assertEqual(r["mapping_status"],"UNSUPPORTED",r)
        self.assertEqual(r["operands"][0]["string_hex"],"000100020003")
        self.assertEqual(codes(r),[])

    def test_incomplete_and_transport_rejection(self):
        cm=cmap(2,b"1 beginbfchar\n<0001> <0041>\nendbfchar")
        r=capture_mapping(composite(cm,b"0001FF"),1)
        self.assertEqual(r["mapping_status"],"UNSUPPORTED",r)
        self.assertEqual(r["operands"][0]["string_hex"],"0001FF")
        self.assertEqual(r["operands"][0]["reason"],"INCOMPLETE_SOURCE_CODE")
        self.assertEqual(codes(r),[])
        data=fixture(b"5 0 R",[stream(b"BT /F1 12 Tf (A) Tj ZZ ET")])
        r=capture_mapping(data,1)
        self.assertEqual(r["status"],"UNSUPPORTED",r)
        self.assertEqual(r["operands"],[])

    def test_existing_run_and_tamper(self):
        data=authored_pdf()
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/"input.pdf"
            p.write_bytes(data)
            store=LocalSourceStore(root/"sources")
            repo=SQLiteRepository(root/"db.sqlite")
            run=IngestionService(store,repo,PDFReader()).ingest(p)["run_id"]
            before=repo.read_pages(run)
            svc=CharacterObservationService(store,repo)
            r=svc.read_declared_mapping(run,2)
            self.assertEqual(r["mapping_status"],"MAPPED",r)
            self.assertEqual(r,capture_mapping(data,2))
            self.assertEqual(repo.read_pages(run),before)
            bad=deepcopy(r)
            bad["operands"][0]["codes"][0]["unicode_codepoints"]=[66]
            with self.assertRaises(ValueError):
                verify(bad,data,2)
            source=repo.source_for_run(run,PDFReader.info)
            store.resolve(source).write_bytes(data+b"tampered")
            with self.assertRaises(ValueError):
                svc.read_declared_mapping(run,2)


if __name__=="__main__":
    unittest.main()
