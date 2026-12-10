"""Independent revision tests. The real-paper regression uses the bundled source."""
import sqlite3
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from core.contracts import Acquisition, Document, Page, PageGeometry, RawBlock, ReaderInfo, Source
from document.contracts import DOCUMENT_CONTRACT_VERSION, DocumentObject, ObjectType, SourceLocation, StructuredDocument
from document.structure_parser import StructureParser, normalize_text
from document.validation import validate_structure
from storage.document_repository import SQLiteRepository, DDL, SCHEMA_VERSION
from storage.structure_repository import StructureRepository

G=PageGeometry(0,(0,0,600,800),(0,0,600,800),(0,0,600,800))
B=(10.,20.,100.,40.)
P=Page(1,'I. INTRODUCTION',G,(RawBlock(0,'text',B,'I.\nINTRODUCTION'),RawBlock(1,'text',(10,50,100,80),'A.\nGeometry'),RawBlock(2,'text',(10,90,100,110),'Fig. 1. A caption.')))
L=SourceLocation(1,B,(0,))
O=DocumentObject('a',ObjectType.SECTION,None,0,'I','Introduction',(L,))

def doc(*objects,run='run',raw='raw'): return StructuredDocument(run,raw,DOCUMENT_CONTRACT_VERSION,tuple(objects))

class Rev01Contracts(unittest.TestCase):
    def test_frozen_contract_and_enum(self):
        with self.assertRaises(AttributeError): O.text='change'
        self.assertEqual(ObjectType('equation'),ObjectType.EQUATION)
        self.assertEqual(len(ObjectType),12)
    def test_multi_location(self):
        obj=replace(O,locations=(L,SourceLocation(2,B)))
        self.assertEqual(validate_structure(doc(obj),(P,replace(P,number=2))),())

class Rev02Validation(unittest.TestCase):
    def codes(self,*objs): return {i.code for i in validate_structure(doc(*objs),(P,))}
    def test_identity_and_sibling_order(self):
        self.assertIn('DUPLICATE_ID',self.codes(O,O))
        self.assertIn('ORDER',self.codes(O,replace(O,object_id='b')))
    def test_parent_and_cycle(self):
        self.assertIn('PARENT',self.codes(replace(O,parent_id='missing')))
        self.assertIn('CYCLE',self.codes(replace(O,parent_id='b'),replace(O,object_id='b',parent_id='a')))
    def test_location_and_raw_reference(self):
        self.assertIn('PAGE',self.codes(replace(O,locations=(replace(L,page=2),))))
        self.assertIn('BBOX',self.codes(replace(O,locations=(replace(L,bbox=(0,0,601,40)),))))
        self.assertIn('BBOX',self.codes(replace(O,locations=(replace(L,bbox=(0,0,float('nan'),40)),))))
        self.assertIn('RAW_REFERENCE',self.codes(replace(O,locations=(replace(L,block_ordinals=(99,)),))))
        self.assertIn('LOCATION',self.codes(replace(O,locations=())))
    def test_unknown_is_warning(self):
        issues=validate_structure(doc(replace(O,kind=ObjectType.UNKNOWN)),(P,))
        self.assertEqual([(i.code,i.severity) for i in issues],[('UNCLASSIFIED','WARNING')])
    def test_rotated_crop_bounds(self):
        g=PageGeometry(90,(0,0,300,400),(30,40,250,350),(0,0,310,220))
        self.assertEqual(validate_structure(doc(replace(O,locations=(SourceLocation(1,(200,280,220,310)),))),(replace(P,geometry=g),)),())

class Rev03Storage(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.repo=SQLiteRepository(Path(self.tmp.name)/'db'); self.s=StructureRepository(self.repo)
        self.raw=self.repo.start(Source('a'*64,5,'key'),Acquisition('local','a'),ReaderInfo('r','1','e','1'))
        self.repo.complete(self.raw,Document(1,{}),(P,))
    def start(self): return self.s.start(self.raw,'parser','1',{'rule':'a'})
    def test_roundtrip_and_immutable_run(self):
        run=self.start(); d=doc(O,run=run,raw=self.raw)
        self.assertEqual(self.s.complete(d),()); self.assertEqual(self.s.load(run),d)
        with self.assertRaises(ValueError): self.s.complete(d)
        self.assertEqual(self.s.load(run),d)
        run2=self.start(); self.s.complete(doc(replace(O,text='new'),run=run2,raw=self.raw))
        self.assertEqual(self.s.load(run),d)
    def test_validation_failure_no_partial_rows(self):
        run=self.start(); issues=self.s.complete(doc(O,replace(O,object_id='b'),run=run,raw=self.raw))
        self.assertTrue(any(i.severity=='ERROR' for i in issues))
        with self.repo.connect() as c:
            self.assertEqual(c.execute('select status from structure_runs where id=?',(run,)).fetchone(),('FAILED',))
            self.assertEqual(c.execute('select count(*) from document_objects').fetchone(),(0,))
    def test_sql_failure_rollback(self):
        run=self.start()
        with self.repo.connect() as c:
            c.execute("CREATE TRIGGER fail_location BEFORE INSERT ON source_locations BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.s.complete(doc(O,run=run,raw=self.raw))
        with self.repo.connect() as c:
            self.assertEqual(c.execute('select count(*) from document_objects').fetchone(),(0,))
            self.assertEqual(c.execute('select status from structure_runs where id=?',(run,)).fetchone(),('FAILED',))
    def test_nonexistent_raw_run(self):
        with self.assertRaises(ValueError): self.s.start('missing','parser','1',{})
    def test_v2_migration_and_atomic_failure(self):
        path=Path(self.tmp.name)/'legacy'
        c=sqlite3.connect(path); c.executescript(DDL); c.execute('PRAGMA user_version=2'); c.execute("INSERT INTO sources VALUES('a',1,'key')"); c.commit(); c.close()
        r=SQLiteRepository(path)
        with r.connect() as c:
            self.assertEqual(c.execute('SELECT * FROM sources').fetchall(),[('a',1,'key')]); self.assertEqual(c.execute('PRAGMA user_version').fetchone(),(SCHEMA_VERSION,))
        path=Path(self.tmp.name)/'bad'
        c=sqlite3.connect(path); c.executescript(DDL); c.execute('PRAGMA user_version=2'); c.execute('CREATE TABLE document_objects(dummy)'); c.commit(); c.close()
        with self.assertRaises(sqlite3.OperationalError): SQLiteRepository(path)
        c=sqlite3.connect(path)
        self.assertEqual(c.execute('PRAGMA user_version').fetchone(),(2,)); self.assertIsNone(c.execute("SELECT 1 FROM sqlite_master WHERE name='structure_runs'").fetchone()); c.close()

class Rev04Parser(unittest.TestCase):
    def test_heading_and_caption(self):
        d,issues=StructureParser().parse('r','raw',(P,))
        self.assertEqual([o.kind for o in d.objects],[ObjectType.SECTION,ObjectType.SECTION,ObjectType.CAPTION])
        self.assertEqual(d.objects[1].parent_id,d.objects[0].object_id)
        self.assertEqual(d.objects[2].parent_id,d.objects[1].object_id)
        self.assertEqual(validate_structure(d,(P,)),())
        self.assertTrue(any(i.code=='REGIONS_UNVERIFIED' for i in issues))
    def test_conservative_normalization(self):
        raw='H₂⁺ −3 eV\nnon-\nequilibrium\n10⁻¹⁵'; self.assertEqual(normalize_text(raw,ObjectType.EQUATION),raw)
        self.assertEqual(normalize_text(raw,ObjectType.UNKNOWN),raw)
        self.assertEqual(normalize_text('ordinary\ntext',ObjectType.PARAGRAPH),'ordinary text')
        self.assertIn('non-\nequilibrium',normalize_text(raw,ObjectType.PARAGRAPH))
    def test_unknown_preserves_raw(self):
        p=replace(P,blocks=(RawBlock(0,'raster_image',B),RawBlock(1,'text',B,'1.2\n0.4')))
        d,_=StructureParser().parse('r','raw',(p,))
        self.assertEqual([o.kind for o in d.objects],[ObjectType.UNKNOWN]*2)
        self.assertEqual(d.objects[1].text,'1.2\n0.4')

class Rev05Integration(unittest.TestCase):
    def test_real_paper_coverage_and_roundtrip(self):
        from reader.pdf_reader import PDFReader
        from storage.source_storage import LocalSourceStore
        from core.ingestion_service import IngestionService
        source=next((Path(__file__).resolve().parents[1]/'sample_workspace'/'sources').rglob('*.pdf'))
        with TemporaryDirectory() as tmp:
            root=Path(tmp); r=SQLiteRepository(root/'db'); sr=StructureRepository(r)
            raw=IngestionService(LocalSourceStore(root/'sources'),r,PDFReader()).ingest(source)['run_id']
            pages=r.read_pages(raw); self.assertEqual(len(pages),16)
            self.assertEqual(sum(len(p.text) for p in pages),71490)
            parser=StructureParser(); run=sr.start(raw,parser.name,parser.version,parser.configuration())
            d,pi=parser.parse(run,raw,pages); self.assertEqual(len(d.objects),514)
            self.assertFalse(any(i.severity=='ERROR' for i in sr.complete(d,pi)))
            self.assertEqual(sr.load(run),d)
            self.assertEqual({(l.page,b) for o in d.objects for l in o.locations for b in l.block_ordinals},{(p.number,b.ordinal) for p in pages for b in p.blocks})
            self.assertEqual(r.read_pages(raw),pages)
            with r.connect() as c:
                self.assertEqual(c.execute('PRAGMA integrity_check').fetchone(),('ok',)); self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
