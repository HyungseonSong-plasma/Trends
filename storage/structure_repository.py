"""Structured-document persistence; no PDF engine or parser dependency."""
from dataclasses import asdict
import json
import uuid
import zlib
from .document_repository import SQLiteRepository, js, now
from document.contracts import DOCUMENT_CONTRACT_VERSION, DocumentObject, ObjectType, SourceLocation, StructuredDocument
from document.evidence import Evidence, digest, verify_page
from document.validation import ValidationIssue, validate_structure

class StructureRepository:
    def __init__(self, database: SQLiteRepository):
        self.database = database  # reuse connection lifecycle and raw read API

    def start(self, raw_run_id: str, parser: str, parser_version: str, configuration: dict) -> str:
        if not parser or not parser_version: raise ValueError('Parser identity is required')
        run=uuid.uuid4().hex
        with self.database.connect() as c:
            if c.execute('SELECT status FROM runs WHERE id=?',(raw_run_id,)).fetchone()!=('SUCCEEDED',):
                raise ValueError('Raw run is not successfully completed')
            c.execute('INSERT INTO structure_runs(id,raw_run_id,parser,parser_version,contract_version,configuration_json,started_at,status) VALUES(?,?,?,?,?,?,?,?)',
                      (run,raw_run_id,parser,parser_version,DOCUMENT_CONTRACT_VERSION,js(configuration),now(),'RUNNING'))
        return run

    def complete(self, document: StructuredDocument, parser_issues: tuple[ValidationIssue,...]=(), *, evidence: Evidence | None = None) -> tuple[ValidationIssue,...]:
        run=document.structure_run_id
        try:
            with self.database.connect() as c:
                c.execute('BEGIN IMMEDIATE')
                if c.execute('SELECT raw_run_id,contract_version,status FROM structure_runs WHERE id=?',(run,)).fetchone()!=(document.raw_run_id,document.contract_version,'RUNNING'):
                    raise ValueError('Structure run identity, contract or status mismatch')
                raw_pages = self.database.read_pages(document.raw_run_id)
                issues=validate_structure(document,raw_pages)+parser_issues
                config = json.loads(c.execute('SELECT configuration_json FROM structure_runs WHERE id=?', (run,)).fetchone()[0])
                if bool(config.get('evidence_schema')) != (evidence is not None):
                    raise ValueError('Evidence requirement mismatch')
                if evidence is not None:
                    evidence.verify(document, raw_pages, config)
                if any(i.severity=='ERROR' for i in issues):
                    c.execute("UPDATE structure_runs SET status='FAILED',finished_at=?,issues_json=?,error=? WHERE id=?",(now(),js([asdict(i) for i in issues]),'Structural validation failed',run))
                    return issues
                for obj in document.objects:
                    c.execute('INSERT INTO document_objects VALUES(?,?,?,?,?,?,?)',(run,obj.object_id,obj.kind.value,obj.parent_id,obj.ordinal,obj.label,obj.text))
                    for n,loc in enumerate(obj.locations):
                        c.execute('INSERT INTO source_locations VALUES(?,?,?,?,?,?)',(run,obj.object_id,n,loc.page,js(loc.bbox),js(loc.block_ordinals)))
                if evidence is not None:
                    c.execute('INSERT INTO structure_evidence VALUES(?,?,?)', (run,evidence.manifest,digest(evidence.manifest)))
                    c.executemany('INSERT INTO structure_page_evidence VALUES(?,?,?,?)',
                                  ((run,p,zlib.compress(s.encode('utf-8'),level=3),digest(s)) for p,s in enumerate(evidence.pages,1)))
                c.execute("UPDATE structure_runs SET status='SUCCEEDED',finished_at=?,issues_json=? WHERE id=?",(now(),js([asdict(i) for i in issues]),run))
                return issues
        except Exception as exc:
            self.fail(run,exc); raise

    def fail(self, run_id: str, error: Exception):
        with self.database.connect() as c:
            c.execute("UPDATE structure_runs SET status='FAILED',finished_at=?,error=? WHERE id=? AND status='RUNNING'",(now(),f'{type(error).__name__}: {error}',run_id))

    def load(self, run_id: str) -> StructuredDocument:
        with self.database.connect() as c:
            row=c.execute("SELECT raw_run_id,contract_version FROM structure_runs WHERE id=? AND status='SUCCEEDED'",(run_id,)).fetchone()
            if row is None: raise ValueError('Structure run is not successfully completed')
            objs=[]
            for oid,kind,parent,ordinal,label,text in c.execute('SELECT object_id,kind,parent_id,ordinal,label,text FROM document_objects WHERE structure_run_id=? ORDER BY rowid',(run_id,)):
                locs=tuple(SourceLocation(p,tuple(json.loads(b)),tuple(json.loads(o))) for p,b,o in c.execute('SELECT page,bbox_json,block_ordinals_json FROM source_locations WHERE structure_run_id=? AND object_id=? ORDER BY ordinal',(run_id,oid)))
                objs.append(DocumentObject(oid,ObjectType(kind),parent,ordinal,label,text,locs))
            return StructuredDocument(run_id,*row,tuple(objs))

    def load_evidence(self, run_id: str, page: int | None = None) -> dict:
        document = self.load(run_id)
        with self.database.connect() as c:
            row = c.execute('SELECT manifest_json,sha256 FROM structure_evidence WHERE structure_run_id=?', (run_id,)).fetchone()
            if row is None:
                raise ValueError('No integrated evidence for this run')
            if digest(row[0]) != row[1]:
                raise ValueError('Evidence manifest integrity mismatch')
            config = json.loads(c.execute('SELECT configuration_json FROM structure_runs WHERE id=?', (run_id,)).fetchone()[0])
            records = c.execute('SELECT page,record_zlib,sha256 FROM structure_page_evidence WHERE structure_run_id=? ORDER BY page', (run_id,)).fetchall()
        try:
            records = [(n,zlib.decompress(blob).decode('utf-8'),sha) for n,blob,sha in records]
        except (zlib.error, UnicodeError, TypeError) as exc:
            raise ValueError('Evidence page integrity mismatch') from exc
        if any(n != i or digest(s) != sha for i,(n,s,sha) in enumerate(records,1)):
            raise ValueError('Evidence page integrity mismatch')
        evidence = Evidence(row[0], tuple(s for _,s,_ in records))
        raw = self.database.read_pages(document.raw_run_id)
        evidence.verify(document, raw, config)
        if page is None:
            return json.loads(evidence.manifest)
        if not 1 <= page <= len(raw):
            raise ValueError('Evidence page out of range')
        return verify_page(evidence.pages[page-1], raw[page-1])
