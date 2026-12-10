import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pymupdf
from core.contracts import Acquisition, Document, Page, PageGeometry, RawBlock, ReaderInfo, Source
from document.evidence import canonical, digest
from document.integrated_parser import IntegratedParser
from reader.pdf_reader import PDFReader, horizontal_fragments
from storage.document_repository import SQLiteRepository, DDL
from storage.structure_repository import StructureRepository
from storage.structure_schema import STRUCTURE_DDL


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'db.sqlite'
        self.db = SQLiteRepository(self.path)
        self.repo = StructureRepository(self.db)
        self.info = ReaderInfo('r','1','e','1')
        self.source = Source('a'*64,5,'key')
        g = PageGeometry(0,(0,0,100,100),(0,0,100,100),(0,0,100,100))
        self.page = Page(1,'1. Introduction',g,(RawBlock(0,'text',(1,1,90,10),'1. Introduction'),
                       RawBlock(1,'text',(-2,20,30,30),'outside'),))
        self.raw = self.db.start(self.source,Acquisition('local','a'),self.info)
        self.db.complete(self.raw,Document(1,{}),(self.page,))
        self.parser = IntegratedParser()

    def parse(self):
        run = self.repo.start(self.raw,self.parser.name,self.parser.version,self.parser.configuration())
        return self.parser.parse(run,self.raw,(self.page,),((self.page,{'blocks':[]},()),))

    def test_roundtrip_preserves_omissions_and_raw(self):
        doc,issues,evidence = self.parse()
        self.assertEqual(len(doc.objects),1)
        self.assertEqual(doc.objects[0].text,self.page.blocks[0].text)
        self.assertIn('PROJECTION_OMITTED',[i.code for i in issues])
        self.repo.complete(doc,issues,evidence=evidence)
        self.assertEqual(self.repo.load(doc.structure_run_id),doc)
        m = self.repo.load_evidence(doc.structure_run_id)
        self.assertEqual(m['projection_omissions'],['p1:b1'])
        self.assertEqual(len(m['nodes']),2)
        self.assertEqual(self.repo.load_evidence(doc.structure_run_id,1)['detail'],{'blocks':[]})
        self.assertEqual(self.db.read_pages(self.raw),(self.page,))
        with self.assertRaisesRegex(ValueError,'out of range'):
            self.repo.load_evidence(doc.structure_run_id,2)

    def test_raw_snapshot_mismatch(self):
        altered = replace(self.page,text='changed')
        with self.assertRaisesRegex(ValueError,'snapshot differs'):
            self.parser.parse('r',self.raw,(self.page,),((altered,{},()),))
        with self.assertRaises(ValueError):
            self.parser.parse('r',self.raw,(self.page,),())

    def test_identity(self):
        self.assertEqual(self.db.source_for_run(self.raw,self.info),self.source)
        with self.assertRaisesRegex(ValueError,'identity'):
            self.db.source_for_run(self.raw,replace(self.info,version='2'))

    def test_evidence_required(self):
        doc,issues,_ = self.parse()
        with self.assertRaisesRegex(ValueError,'requirement mismatch'):
            self.repo.complete(doc,issues)
        with self.assertRaises(ValueError):
            self.repo.load(doc.structure_run_id)

    def test_projection_mismatch(self):
        doc,issues,evidence = self.parse()
        with self.assertRaisesRegex(ValueError,'manifest mismatch'):
            self.repo.complete(replace(doc,objects=()),issues,evidence=evidence)

    def test_tamper_and_rollback(self):
        doc,issues,evidence = self.parse()
        with self.db.connect() as c:
            c.execute("CREATE TRIGGER reject_evidence BEFORE INSERT ON structure_page_evidence BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.complete(doc,issues,evidence=evidence)
        with self.db.connect() as c:
            for table in ('document_objects','source_locations','structure_evidence','structure_page_evidence'):
                self.assertEqual(c.execute(f'SELECT count(*) FROM {table}').fetchone(),(0,))
            self.assertEqual(c.execute('SELECT status FROM structure_runs').fetchone(),('FAILED',))
            c.execute('DROP TRIGGER reject_evidence')
        doc,issues,evidence = self.parse()
        self.repo.complete(doc,issues,evidence=evidence)
        with self.db.connect() as c:
            c.execute("UPDATE structure_page_evidence SET record_zlib=x'0000'")
        with self.assertRaisesRegex(ValueError,'integrity mismatch'):
            self.repo.load_evidence(doc.structure_run_id)

    def test_legacy_migration(self):
        path = self.path.with_name('old')
        with closing(sqlite3.connect(path)) as c, c:
            c.executescript(DDL+STRUCTURE_DDL)
            c.execute('PRAGMA user_version=3')
            c.execute("INSERT INTO sources VALUES('old',1,'key')")
        repo = SQLiteRepository(path)
        with repo.connect() as c:
            self.assertEqual(c.execute('PRAGMA user_version').fetchone(),(4,))
            self.assertEqual(c.execute('SELECT * FROM sources').fetchall(),[('old',1,'key')])

    def test_reader_one_open_and_equal_raw_detail(self):
        path = self.path.with_suffix('.pdf')
        with pymupdf.open() as pdf:
            for i in range(3):
                page = pdf.new_page(); page.insert_text((20,40),f'Page {i}')
            pdf.save(path)
        reader = PDFReader()
        old = [(p,reader.detailed_layout(path,p.number)) for p in reader.pages(path)]
        with patch('reader.pdf_reader.pymupdf.open', wraps=pymupdf.open) as call:
            self.assertEqual(list(reader.pages_with_detail(path)),old)
            self.assertEqual(call.call_count,1)

    def test_rehashed_detail_mismatch(self):
        doc,issues,evidence = self.parse()
        record = json.loads(evidence.pages[0]); record['detail']={'blocks':[{}]}
        pages = (canonical(record),)
        manifest = json.loads(evidence.manifest); manifest['page_sha256']=[digest(pages[0])]
        with self.assertRaisesRegex(ValueError,'detail snapshot mismatch'):
            self.repo.complete(doc,issues,evidence=replace(evidence,manifest=canonical(manifest),pages=pages))

    def test_legacy_no_evidence(self):
        from document.structure_parser import StructureParser
        parser = StructureParser(); run=self.repo.start(self.raw,parser.name,parser.version,parser.configuration())
        # Use integrated valid projection as legacy test document; legacy does not require evidence.
        doc,_,_=self.parse(); self.repo.complete(replace(doc,structure_run_id=run))
        with self.assertRaisesRegex(ValueError,'No integrated evidence'):
            self.repo.load_evidence(run)

    def test_cli_integration(self):
        from cli import main
        path = self.path.with_suffix('.pdf')
        with pymupdf.open() as pdf:
            p = pdf.new_page(); p.insert_text((20,40),'1. Introduction'); pdf.save(path)
        workspace = self.path.with_name('workspace')
        def command(*args):
            out = StringIO()
            with patch('sys.argv',['cli','--workspace',str(workspace),*args]), redirect_stdout(out):
                self.assertEqual(main(),0)
            return json.loads(out.getvalue())
        raw = command('ingest',str(path))['run_id']
        legacy = command('structure',raw)
        integrated = command('structure',raw,'--parser','integrated')
        self.assertEqual(legacy['status'],'SUCCEEDED')
        self.assertEqual(integrated['status'],'SUCCEEDED')
        run = integrated['structure_run_id']
        self.assertEqual(command('show-evidence',run)['raw_run_id'],raw)
        self.assertEqual(command('show-evidence',run,'--page','1')['page'],1)
        self.assertEqual(command('show-structure',run)['raw_run_id'],raw)

    def test_rehashed_label_mismatch(self):
        doc,issues,evidence = self.parse()
        record = json.loads(evidence.pages[0]); record['semantic']['blocks']=[]
        pages = (canonical(record),)
        manifest = json.loads(evidence.manifest); manifest['page_sha256']=[digest(pages[0])]
        with self.assertRaisesRegex(ValueError,'block labels mismatch'):
            self.repo.complete(doc,issues,evidence=replace(evidence,manifest=canonical(manifest),pages=pages))

    def test_valid_compressed_but_changed_evidence(self):
        import zlib
        doc,issues,evidence = self.parse()
        self.repo.complete(doc,issues,evidence=evidence)
        with self.db.connect() as c:
            c.execute('UPDATE structure_page_evidence SET record_zlib=?',(zlib.compress(b'{}'),))
        with self.assertRaisesRegex(ValueError,'integrity mismatch'):
            self.repo.load_evidence(doc.structure_run_id)

    def test_evidence_invalid_fields(self):
        mutations = [
            ('configuration', lambda m,r: m.update(configuration={}), 'manifest mismatch'),
            ('partition', lambda m,r: m.update(nodes=m['nodes'][:1]), 'source partition mismatch'),
            ('raw', lambda m,r: r.update(raw_sha256='0'*64), 'raw snapshot mismatch'),
            ('layout', lambda m,r: r['semantic']['physical']['segmentation']['layout'].update(page=2), 'layout page mismatch'),
            ('duplicate', lambda m,r: r.update(fragments=[{'source':[0,0,0]},{'source':[0,0,0]}]), 'Duplicate evidence fragment'),
            ('region', lambda m,r: r['semantic']['regions'].append({'raw_ordinals':[99],'caption_options':[],'grid':None}), 'Broken evidence raw reference'),
            ('grid', lambda m,r: r['semantic']['regions'].append({'raw_ordinals':[],'caption_options':[],'grid':{'rows':[[[0,0,0],[0,0,1]]]}}), 'Broken evidence detail reference'),
        ]
        for name,mutate,error in mutations:
            with self.subTest(name=name):
                doc,issues,evidence=self.parse()
                manifest=json.loads(evidence.manifest);record=json.loads(evidence.pages[0])
                mutate(manifest,record)
                pages=(canonical(record),);manifest['page_sha256']=[digest(pages[0])]
                with self.assertRaisesRegex(ValueError,error):
                    self.repo.complete(doc,issues,evidence=replace(evidence,manifest=canonical(manifest),pages=pages))

    def test_empty_input(self):
        with self.assertRaisesRegex(ValueError,'No source pages'):
            self.parser.parse('r','raw',(),())

    def test_manifest_and_raw_db_tamper(self):
        doc,issues,evidence=self.parse(); self.repo.complete(doc,issues,evidence=evidence)
        with self.db.connect() as c:
            c.execute("UPDATE structure_evidence SET manifest_json='{}'")
        with self.assertRaisesRegex(ValueError,'manifest integrity mismatch'):
            self.repo.load_evidence(doc.structure_run_id)
        with self.db.connect() as c:
            c.execute('UPDATE structure_evidence SET manifest_json=?',(evidence.manifest,))
            c.execute("UPDATE pages SET text='different'")
        with self.assertRaisesRegex(ValueError,'raw snapshot mismatch'):
            self.repo.load_evidence(doc.structure_run_id)
