"""Opt-in installed product transport and failure isolation controls."""
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import subprocess
import sys

from reader.native_character_transport import capture_operands,verify,MAX_BYTES
from reader.pdf_reader import PDFReader
from core.character_observation_service import CharacterObservationService
from core.ingestion_service import IngestionService
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from .native_character_transport import audit
from .character_occurrence_audit import CASES,fixture
from .test_character_stream_inventory import fixture as stream_fixture,form
from .text_font_audit import stream


@unittest.skipUnless(sys.platform=="linux","Linux worker required")
class ProductTransportTests(unittest.TestCase):
    def test_frozen_candidate_parity(self):
        contents=[(content,crop,unknown) for _,content,_,_,crop,unknown in CASES]
        contents.append((br"""BT /F1 12 Tf <41004280e9> Tj [(A\050\051\\) 0 <80e9>] TJ (A) ' 0 0 <00FF> " ET""",False,False))
        for content,crop,unknown in contents:
            with self.subTest(content=content):
                data=fixture(content,crop,unknown)
                old=audit(data,1,trusted_fixture=True)
                new=capture_operands(data,1)
                self.assertEqual(new["status"],"CONDITIONAL_MATCH",new)
                for key in ("source_sha256","page","status","reason","stream","normalized_b64","rows","original_operator_identity"):
                    self.assertEqual(new[key],old[key])
                self.assertEqual(new["unicode_mapping"],"NOT_EVALUATED")
                self.assertEqual(new["schema_version"],"1.0")

    def test_native_unsupported_structures(self):
        inputs=[
            fixture(b"BT /F1 12 Tf (A) Tj ZZ (B) Tj ET",False,False),
            stream_fixture(b"[5 0 R 6 0 R]",[stream(b"BT /F1 12 Tf (A) Tj"),stream(b"(B) Tj ET")]),
            stream_fixture(b"5 0 R",[stream(b"BT /F1 12 Tf (A) Tj ET /Outer Do"),
                form(b"BT /F1 12 Tf (B) Tj ET",b"/Resources << /Font << /F1 3 0 R >> >>")],
                b"/Font << /F1 3 0 R >> /XObject << /Outer 6 0 R >>")]
        for data in inputs:
            r=capture_operands(data,1)
            self.assertEqual(r["status"],"UNSUPPORTED",r)
            self.assertTrue(r["reason"])
            self.assertEqual(r["rows"],[])

    def test_worker_failure_and_timeout(self):
        data=fixture(CASES[0][1],False,False)
        with patch("reader.native_character_transport.subprocess.run",
                   return_value=subprocess.CompletedProcess([], -11)):
            r=capture_operands(data,1)
            self.assertEqual((r["status"],r["reason"],r["rows"]),("UNSUPPORTED","WORKER_FAILED",[]))
        with patch("reader.native_character_transport.subprocess.run",
                   side_effect=subprocess.TimeoutExpired("worker",10)):
            r=capture_operands(data,1)
            self.assertEqual((r["status"],r["reason"],r["rows"]),("UNSUPPORTED","WORKER_TIMEOUT",[]))
        with patch("reader.native_character_transport.sys.platform","freebsd"):
            self.assertEqual(capture_operands(data,1)["reason"],"UNSUPPORTED_PLATFORM")

    def test_source_limits_and_tamper(self):
        self.assertEqual(capture_operands(b"%PDF-"+b" "*MAX_BYTES,1)["reason"],"SOURCE_LIMIT")
        self.assertEqual(capture_operands(b"bad",1)["reason"],"SOURCE_LIMIT")
        data=fixture(CASES[0][1],False,False)
        r=capture_operands(data,1)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH")
        self.assertTrue(verify(r,data,1))
        bad=deepcopy(r)
        bad["rows"][0]["string_hex"]="FFFF"
        with self.assertRaises(ValueError):
            verify(bad,data,1)
        for page in (0,True,1.5):
            with self.assertRaises(ValueError):
                capture_operands(data,page)

    def test_actual_run_integration(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"input.pdf"
            data=fixture(CASES[1][1],False,False)
            path.write_bytes(data)
            store=LocalSourceStore(root/"sources")
            repo=SQLiteRepository(root/"db.sqlite")
            run=IngestionService(store,repo,PDFReader()).ingest(path)["run_id"]
            before=repo.read_pages(run)
            svc=CharacterObservationService(store,repo)
            r=svc.read_source_operands(run,1)
            self.assertEqual(r["status"],"CONDITIONAL_MATCH",r)
            self.assertEqual([x["string_hex"] for x in r["rows"]],["58","58"])
            self.assertEqual(len(svc.read_page(run,1).trace_refs),2)
            self.assertEqual(repo.read_pages(run),before)
            self.assertEqual(r,capture_operands(data,1))
            self.assertEqual(svc.read_source_operands(run,2)["status"],"UNSUPPORTED")
            source=repo.source_for_run(run,PDFReader.info)
            store.resolve(source).write_bytes(data+b"tampered")
            with self.assertRaises(ValueError):
                svc.read_source_operands(run,1)


if __name__=="__main__":
    unittest.main()
