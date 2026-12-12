"""Product API parity and actual raw-run source integration controls."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace,asdict

from reader.character_observation import capture,verify,serialize
from reader.pdf_reader import PDFReader
from core.character_observation_service import CharacterObservationService
from core.ingestion_service import IngestionService
from core.contracts import Acquisition,ReaderInfo
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from verification.general_processing.character_observation import capture as audit_capture
from verification.general_processing.character_occurrence_audit import CASES,fixture
from verification.general_processing.text_font_audit import authored_pdf


class ProductObservationTests(unittest.TestCase):
    def test_exact_audit_parity(self):
        for name,content,_,_,crop,unknown in CASES:
            with self.subTest(name=name):
                data=fixture(content,crop,unknown)
                r=capture(data,1)
                fields=asdict(r)
                self.assertEqual(fields.pop("schema_version"),"1.0")
                self.assertEqual(fields,asdict(audit_capture(data,1)))
                self.assertTrue(verify(r,data,1))
                self.assertEqual(json.loads(serialize(r))["schema_version"],"1.0")

    def test_actual_ingestion_read(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"input.pdf"
            data=fixture(CASES[1][1],False,False)
            path.write_bytes(data)
            store=LocalSourceStore(root/"sources")
            repo=SQLiteRepository(root/"db.sqlite")
            run=IngestionService(store,repo,PDFReader()).ingest(path)["run_id"]
            before=repo.read_pages(run)
            r=CharacterObservationService(store,repo).read_page(run,1)
            self.assertEqual(r,capture(data,1))
            self.assertEqual(len(r.trace_refs),2)
            self.assertEqual(repo.read_pages(run),before)
            with self.assertRaises(ValueError):
                CharacterObservationService(store,repo).read_page(run,2)
            for bad in (0,True,1.0):
                with self.assertRaises(ValueError):
                    CharacterObservationService(store,repo).read_page(run,bad)
            source=repo.source_for_run(run,PDFReader.info)
            store.resolve(source).write_bytes(data+b"tampered")
            with self.assertRaises(ValueError):
                CharacterObservationService(store,repo).read_page(run,1)

    def test_successful_run_and_exact_reader_required(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"input.pdf"
            path.write_bytes(authored_pdf())
            store=LocalSourceStore(root/"sources")
            repo=SQLiteRepository(root/"db.sqlite")
            source=store.put(path)
            svc=CharacterObservationService(store,repo)
            run=repo.start(source,Acquisition("local","fixture"),PDFReader.info)
            with self.assertRaises(ValueError):
                svc.read_page(run,1)
            wrong=ReaderInfo("PDFReader","old","PyMuPDF",PDFReader.info.engine_version)
            run=repo.start(source,Acquisition("local","fixture"),wrong)
            repo.complete(run,PDFReader().inspect(path),PDFReader().pages(path))
            with self.assertRaises(ValueError):
                svc.read_page(run,1)

    def test_snapshot_tamper_and_input(self):
        data=authored_pdf()
        r=capture(data,1)
        for bad in (replace(r,trace_refs=()),replace(r,source_sha256="0"*64),
                    replace(r,schema_version="old")):
            with self.assertRaises(ValueError):
                verify(bad,data,1)
        with self.assertRaises(ValueError):
            capture(b"not a PDF",1)
        with self.assertRaises(TypeError):
            capture(bytearray(data),1)


if __name__=="__main__":
    unittest.main()
