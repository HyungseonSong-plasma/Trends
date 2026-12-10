"""Additional contract and migration tests for v0.3."""
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import pymupdf
from core.contracts import (
    CONTRACT_VERSION, Acquisition, Document, PageGeometry, RawBlock, ReaderInfo, Source,
)
from core.ingestion_service import IngestionService
from reader.pdf_reader import PDFReader
from storage.document_repository import SCHEMA_VERSION, SQLiteRepository

# Exact v0.2 DDL retained as a migration test fixture, not runtime code.
V1_DDL = "\nCREATE TABLE sources(sha256 TEXT PRIMARY KEY, size INTEGER NOT NULL, storage_key TEXT NOT NULL UNIQUE);\nCREATE TABLE runs(id TEXT PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES sources(sha256),\n  acquisition_kind TEXT NOT NULL, origin TEXT NOT NULL, final_url TEXT,\n  reader TEXT NOT NULL, reader_version TEXT NOT NULL, contract_version TEXT NOT NULL,\n  started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL CHECK(status IN ('RUNNING','SUCCEEDED','FAILED')),\n  document_json TEXT, error TEXT);\nCREATE TABLE pages(run_id TEXT NOT NULL REFERENCES runs(id), number INTEGER NOT NULL CHECK(number>0),\n  text TEXT NOT NULL, geometry_json TEXT NOT NULL, warnings_json TEXT NOT NULL, PRIMARY KEY(run_id,number));\nCREATE TABLE blocks(run_id TEXT NOT NULL, page INTEGER NOT NULL, ordinal INTEGER NOT NULL,\n  kind TEXT NOT NULL, bbox_json TEXT NOT NULL, text TEXT, attributes_json TEXT,\n  PRIMARY KEY(run_id,page,ordinal), FOREIGN KEY(run_id,page) REFERENCES pages(run_id,number));\nCREATE INDEX runs_source ON runs(sha256,status);\n"

class ContractTests(unittest.TestCase):
    def test_service_passes_only_reader_info(self):
        store, repo, reader = Mock(), Mock(), Mock()
        store.put.return_value = Source('a'*64, 5, 'key')
        store.resolve.return_value = Path('original.pdf')
        reader.info = ReaderInfo('test','1','engine','2')
        reader.inspect.return_value = Document(1,{})
        reader.pages.return_value = iter(())
        repo.start.return_value = 'run'
        IngestionService(store, repo, reader).ingest(Path('input.pdf'))
        repo.start.assert_called_once_with(store.put.return_value, Acquisition('local','input.pdf'), reader.info)

    def test_geometry_and_raw_block_contract(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'crop.pdf'
            with pymupdf.open() as doc:
                p = doc.new_page(width=300,height=400)
                p.insert_text((60,90),'geometry')
                p.set_cropbox(pymupdf.Rect(30,40,250,350))
                p.set_rotation(90)
                doc.save(path)
            page = next(PDFReader().pages(path))
            self.assertEqual(page.number,1)
            self.assertIsInstance(page.geometry,PageGeometry)
            self.assertEqual(page.geometry.rotation,90)
            self.assertEqual(page.geometry.cropbox,(30,40,250,350))
            self.assertEqual(page.geometry.rendered_rect,(0,0,310,220))
            self.assertIsInstance(page.blocks[0],RawBlock)
            self.assertAlmostEqual(page.blocks[0].bbox[0],30,places=3)
            self.assertEqual(page.blocks[0].ordinal,0)
            self.assertEqual(page.blocks[0].kind,'text')

    def test_reader_versions_persist_separately(self):
        with TemporaryDirectory() as tmp:
            repo = SQLiteRepository(Path(tmp)/'db.sqlite3')
            info = PDFReader.info
            run = repo.start(Source('a'*64,5,'key'),Acquisition('local','a.pdf'),info)
            with repo.connect() as c:
                row = c.execute('SELECT reader,reader_version,engine,engine_version,contract_version FROM runs WHERE id=?',(run,)).fetchone()
            self.assertEqual(row,(info.name,info.version,info.engine,info.engine_version,CONTRACT_VERSION))
            self.assertEqual(info.engine_version,pymupdf.VersionBind)

    def test_v1_migration_preserves_all_legacy_rows(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'db.sqlite3'
            with closing(sqlite3.connect(path)) as c, c:
                c.executescript(V1_DDL)
                c.execute('PRAGMA user_version=1')
                c.execute('INSERT INTO sources VALUES(?,?,?)',('a'*64,5,'key'))
                c.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',('old','a'*64,'local','a.pdf',None,'PyMuPDF','1.26.7','1.0','start','finish','SUCCEEDED','{}',None))
                c.execute('INSERT INTO pages VALUES(?,?,?,?,?)',('old',1,'original','{}','[]'))
                c.execute('INSERT INTO blocks VALUES(?,?,?,?,?,?,?)',('old',1,0,'text','[0,0,1,1]','original','null'))
                before={t:c.execute('SELECT * FROM '+t).fetchall() for t in ('sources','runs','pages','blocks')}
            repo=SQLiteRepository(path)
            SQLiteRepository(path) # idempotent reopen
            with repo.connect() as c:
                self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],SCHEMA_VERSION)
                for t in ('sources','pages','blocks'):
                    self.assertEqual(c.execute('SELECT * FROM '+t).fetchall(),before[t])
                self.assertEqual(c.execute('SELECT * FROM runs').fetchone(),before['runs'][0]+(None,None))
                self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
            repo.start(Source('a'*64,5,'key'),Acquisition('local','a.pdf'),PDFReader.info)

    def test_migration_failure_is_atomic(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'db.sqlite3'
            with closing(sqlite3.connect(path)) as c, c:
                c.executescript(V1_DDL)
                c.execute('ALTER TABLE runs ADD COLUMN engine_version TEXT')
                c.execute('PRAGMA user_version=1')
            with self.assertRaises(sqlite3.OperationalError): SQLiteRepository(path)
            with closing(sqlite3.connect(path)) as c, c:
                self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],1)
                self.assertNotIn('engine',[r[1] for r in c.execute('PRAGMA table_info(runs)')])

if __name__=='__main__': unittest.main()
