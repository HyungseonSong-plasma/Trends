"""Structured-document persistence; no PDF engine or parser dependency."""
from dataclasses import asdict
import json
import uuid
from .document_repository import SQLiteRepository, js, now
from ..document.contracts import DOCUMENT_CONTRACT_VERSION, DocumentObject, ObjectType, SourceLocation, StructuredDocument
from ..document.validation import ValidationIssue, validate_structure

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

    def complete(self, document: StructuredDocument, parser_issues: tuple[ValidationIssue,...]=()) -> tuple[ValidationIssue,...]:
        run=document.structure_run_id
        try:
            with self.database.connect() as c:
                c.execute('BEGIN IMMEDIATE')
                if c.execute('SELECT raw_run_id,contract_version,status FROM structure_runs WHERE id=?',(run,)).fetchone()!=(document.raw_run_id,document.contract_version,'RUNNING'):
                    raise ValueError('Structure run identity, contract or status mismatch')
                issues=validate_structure(document,self.database.read_pages(document.raw_run_id))+parser_issues
                if any(i.severity=='ERROR' for i in issues):
                    c.execute("UPDATE structure_runs SET status='FAILED',finished_at=?,issues_json=?,error=? WHERE id=?",(now(),js([asdict(i) for i in issues]),'Structural validation failed',run))
                    return issues
                for obj in document.objects:
                    c.execute('INSERT INTO document_objects VALUES(?,?,?,?,?,?,?)',(run,obj.object_id,obj.kind.value,obj.parent_id,obj.ordinal,obj.label,obj.text))
                    for n,loc in enumerate(obj.locations):
                        c.execute('INSERT INTO source_locations VALUES(?,?,?,?,?,?)',(run,obj.object_id,n,loc.page,js(loc.bbox),js(loc.block_ordinals)))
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
