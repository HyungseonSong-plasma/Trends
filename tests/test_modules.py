import hashlib
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import pymupdf
from collection.paper_downloader import acquire_pdf
from core.contracts import Document, Page, PageGeometry, ReaderInfo
from core.ingestion_service import IngestionService
from reader.pdf_reader import PDFReader
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository

SAMPLE = next((Path(__file__).resolve().parents[1]/'sample_workspace'/'sources').glob('*/*.pdf'))

class ModuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = LocalSourceStore(self.root/'sources')
        self.repo = SQLiteRepository(self.root/'db.sqlite3')
        self.reader = PDFReader()
        self.service = IngestionService(self.store,self.repo,self.reader)

    def test_actual_paper(self):
        r = self.service.ingest(SAMPLE)
        self.assertEqual((r['pages'],r['pages_with_text'],r['text_characters'],r['embedded_image_occurrences']),(16,16,71490,11))
        with self.repo.connect() as c:
            rows = c.execute('SELECT number,text FROM pages WHERE run_id=? ORDER BY number',(r['run_id'],)).fetchall()
            self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
        with pymupdf.open(SAMPLE) as doc:
            self.assertEqual(rows,[(p.number+1,p.get_text('text',sort=False)) for p in doc])
        self.assertFalse(list(self.root.rglob('*.png')))
        self.assertFalse(list(self.root.rglob('*.json')))

    def test_duplicate_source_independent_runs(self):
        a,b = self.service.ingest(SAMPLE),self.service.ingest(SAMPLE)
        self.assertNotEqual(a['run_id'],b['run_id'])
        self.assertEqual(len(list((self.root/'sources').rglob('*.pdf'))),1)
        with self.repo.connect() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM sources').fetchone()[0],1)
            self.assertEqual(c.execute("SELECT count(*) FROM runs WHERE status='SUCCEEDED'").fetchone()[0],2)

    def test_corrupt_source_rejected(self):
        s = self.store.put(SAMPLE)
        path = self.store.resolve(s)
        path.write_bytes(b'bad')
        with self.assertRaises(ValueError): self.store.resolve(s)
        with self.assertRaises(ValueError): self.store.put(SAMPLE)

    def test_invalid_signature_and_limit(self):
        p = self.root/'invalid.pdf'; p.write_bytes(b'html')
        with self.assertRaises(ValueError): self.service.ingest(p)
        with self.assertRaises(ValueError): LocalSourceStore(self.root/'small',max_bytes=100).put(SAMPLE)
        self.assertFalse(list((self.root/'sources').rglob('*.pdf')))

    def test_partial_failure_is_atomic(self):
        class FailedReader:
            info=ReaderInfo('fake','1','fake-engine','1')
            def inspect(self,path): return Document(2,{})
            def pages(self,path):
                yield Page(1,'first',PageGeometry(0,(0,0,10,10),(0,0,10,10),(0,0,10,10)),())
                raise RuntimeError('injected')
        with self.assertRaises(RuntimeError): IngestionService(self.store,self.repo,FailedReader()).ingest(SAMPLE)
        with self.repo.connect() as c:
            self.assertEqual(c.execute('SELECT status FROM runs').fetchone()[0],'FAILED')
            self.assertEqual(c.execute('SELECT count(*) FROM pages').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM blocks').fetchone()[0],0)

    def test_page_count_mismatch_rolls_back(self):
        with patch.object(self.reader,'inspect',return_value=Document(17,{})):
            with self.assertRaises(ValueError): self.service.ingest(SAMPLE)
        with self.repo.connect() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM pages').fetchone()[0],0)

    def test_blank_page(self):
        p=self.root/'blank.pdf'
        with pymupdf.open() as d: d.new_page(); d.save(p)
        self.service.ingest(p)
        with self.repo.connect() as c:
            self.assertEqual(json.loads(c.execute('SELECT warnings_json FROM pages').fetchone()[0]),['NO_TEXT_LAYER'])

    def test_render_and_layout_on_demand(self):
        s=self.store.put(SAMPLE); p=self.store.resolve(s)
        for data in (self.reader.render(p,9,dpi=72),self.reader.render(p,9,dpi=72,bbox=(20,30,200,200))):
            self.assertTrue(data.startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertTrue(self.reader.detailed_layout(p,9)['blocks'])
        with self.assertRaises(ValueError): self.reader.render(p,17)
        self.assertFalse(list(self.root.rglob('*.png')))

    def test_rotated_clip(self):
        p=self.root/'rotated.pdf'
        with pymupdf.open() as d:
            page=d.new_page(width=200,height=300); page.set_rotation(90); d.save(p)
        data=self.reader.render(p,1,dpi=72,bbox=(10,20,70,100))
        pix=pymupdf.Pixmap(data)
        self.assertEqual((pix.width,pix.height),(80,60))

    def test_schema_version_refusal(self):
        with self.repo.connect() as c: c.execute('PRAGMA user_version=99')
        with self.assertRaises(RuntimeError): SQLiteRepository(self.repo.path)

    def test_http_acquisition(self):
        body=SAMPLE.read_bytes()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self):
                data=body if self.path=='/pdf' else b'<html>error</html>'
                self.send_response(200); self.end_headers(); self.wfile.write(data)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        try:
            url=f'http://127.0.0.1:{server.server_port}'
            with acquire_pdf(url+'/pdf') as (p,acq):
                self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),hashlib.sha256(body).hexdigest())
                r=self.service.ingest(p,acq)
            self.assertFalse(p.exists())
            with self.repo.connect() as c:
                self.assertEqual(c.execute('SELECT acquisition_kind,origin FROM runs WHERE id=?',(r['run_id'],)).fetchone(),('http',url+'/pdf'))
            with self.assertRaises(ValueError):
                with acquire_pdf(url+'/html'): pass
            with self.assertRaises(ValueError):
                with acquire_pdf(url+'/pdf',max_bytes=100): pass
        finally:
            server.shutdown();server.server_close();t.join()

if __name__=='__main__': unittest.main()
