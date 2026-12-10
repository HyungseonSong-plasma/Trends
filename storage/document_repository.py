"""Transactional local repository. One complete snapshot per successful run."""
import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from typing import Iterable
from datetime import datetime, timezone
from pathlib import Path
from core.contracts import (CONTRACT_VERSION, Acquisition, Document, ExtractionResult,
                              Page, PageGeometry, RawBlock, ReaderInfo, Source)
from .structure_schema import STRUCTURE_DDL, EVIDENCE_DDL

SCHEMA_VERSION = 4

DDL = '''
CREATE TABLE sources(sha256 TEXT PRIMARY KEY, size INTEGER NOT NULL, storage_key TEXT NOT NULL UNIQUE);
CREATE TABLE runs(id TEXT PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES sources(sha256),
  acquisition_kind TEXT NOT NULL, origin TEXT NOT NULL, final_url TEXT,
  reader TEXT NOT NULL, reader_version TEXT NOT NULL, contract_version TEXT NOT NULL,
  started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL CHECK(status IN ('RUNNING','SUCCEEDED','FAILED')),
  document_json TEXT, error TEXT, engine TEXT, engine_version TEXT);
CREATE TABLE pages(run_id TEXT NOT NULL REFERENCES runs(id), number INTEGER NOT NULL CHECK(number>0),
  text TEXT NOT NULL, geometry_json TEXT NOT NULL, warnings_json TEXT NOT NULL, PRIMARY KEY(run_id,number));
CREATE TABLE blocks(run_id TEXT NOT NULL, page INTEGER NOT NULL, ordinal INTEGER NOT NULL,
  kind TEXT NOT NULL, bbox_json TEXT NOT NULL, text TEXT, attributes_json TEXT,
  PRIMARY KEY(run_id,page,ordinal), FOREIGN KEY(run_id,page) REFERENCES pages(run_id,number));
CREATE INDEX runs_source ON runs(sha256,status);
'''

def js(value): return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
def now(): return datetime.now(timezone.utc).isoformat()

class SQLiteRepository:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            version = c.execute('PRAGMA user_version').fetchone()[0]
            if version == 0:
                if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
                    raise RuntimeError('Refusing to initialize unknown database')
                for statement in DDL.strip().split(';'):
                    if statement.strip(): c.execute(statement)
                version = 2
            elif version == 1:
                c.execute('ALTER TABLE runs ADD COLUMN engine TEXT')
                c.execute('ALTER TABLE runs ADD COLUMN engine_version TEXT')
                version = 2
            if version == 2:
                for statement in STRUCTURE_DDL.strip().split(';'):
                    if statement.strip(): c.execute(statement)
                version = 3
            if version == 3:
                for statement in EVIDENCE_DDL.strip().split(';'):
                    if statement.strip(): c.execute(statement)
                c.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
            elif version != SCHEMA_VERSION:
                raise RuntimeError(f'Unsupported schema version: {version}')

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=30)
        try:
            c.execute('PRAGMA foreign_keys=ON')
            with c:
                yield c
        finally:
            c.close()

    def start(self, source: Source, acquisition: Acquisition, reader_info: ReaderInfo) -> str:
        run = uuid.uuid4().hex
        with self.connect() as c:
            c.execute('INSERT OR IGNORE INTO sources VALUES(?,?,?)',(source.sha256,source.size,source.key))
            if c.execute('SELECT size,storage_key FROM sources WHERE sha256=?',(source.sha256,)).fetchone() != (source.size,source.key):
                raise ValueError('Source registry integrity mismatch')
            c.execute('INSERT INTO runs(id,sha256,acquisition_kind,origin,final_url,reader,reader_version,contract_version,engine,engine_version,started_at,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (run,source.sha256,acquisition.kind,acquisition.origin,acquisition.final_url,reader_info.name,reader_info.version,CONTRACT_VERSION,reader_info.engine,reader_info.engine_version,now(),'RUNNING'))
        return run

    def complete(self, run_id: str, document: Document, pages: Iterable[Page]) -> ExtractionResult:
        counts = dict(pages=0,pages_with_text=0,text_characters=0,blocks=0,embedded_image_occurrences=0)
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT status FROM runs WHERE id=?',(run_id,)).fetchone() != ('RUNNING',):
                raise ValueError('Run is not active')
            for p in pages:
                if p.number != counts['pages']+1:
                    raise ValueError('Pages must be contiguous and one-based')
                c.execute('INSERT INTO pages VALUES(?,?,?,?,?)',(run_id,p.number,p.text,js(asdict(p.geometry)),js(p.warnings)))
                for b in p.blocks:
                    c.execute('INSERT INTO blocks VALUES(?,?,?,?,?,?,?)',(run_id,p.number,b.ordinal,b.kind,js(b.bbox),b.text,js(b.attributes)))
                counts['pages'] += 1
                counts['pages_with_text'] += bool(p.text.strip())
                counts['text_characters'] += len(p.text)
                counts['blocks'] += len(p.blocks)
                counts['embedded_image_occurrences'] += sum(b.kind=='raster_image' for b in p.blocks)
            if counts['pages'] != document.page_count or not counts['pages']:
                raise ValueError('Page count mismatch')
            c.execute("UPDATE runs SET status='SUCCEEDED',finished_at=?,document_json=? WHERE id=?",(now(),js({'page_count':document.page_count,'metadata':document.metadata,'warnings':document.warnings,'counts':counts}),run_id))
        return {'run_id':run_id,'status':'SUCCEEDED',**counts}

    def fail(self, run_id: str, error: Exception) -> None:
        with self.connect() as c:
            c.execute("UPDATE runs SET status='FAILED',finished_at=?,error=? WHERE id=? AND status='RUNNING'",(now(),f'{type(error).__name__}: {error}',run_id))

    def source(self, sha):
        with self.connect() as c:
            row = c.execute('SELECT sha256,size,storage_key FROM sources WHERE sha256=?',(sha,)).fetchone()
        if row is None: raise KeyError(sha)
        return Source(*row)

    def read_pages(self, run_id: str) -> tuple[Page, ...]:
        """Public read API for immutable, successfully completed raw runs."""
        with self.connect() as c:
            if c.execute('SELECT status FROM runs WHERE id=?',(run_id,)).fetchone() != ('SUCCEEDED',):
                raise ValueError('Raw run is not successfully completed')
            pages=[]
            for n,text,geometry,warnings in c.execute('SELECT number,text,geometry_json,warnings_json FROM pages WHERE run_id=? ORDER BY number',(run_id,)):
                g=json.loads(geometry)
                geom=PageGeometry(g['rotation'],tuple(g['mediabox']),tuple(g['cropbox']),tuple(g['rendered_rect']))
                blocks=tuple(RawBlock(o,k,tuple(json.loads(b)),t,json.loads(a)) for o,k,b,t,a in c.execute('SELECT ordinal,kind,bbox_json,text,attributes_json FROM blocks WHERE run_id=? AND page=? ORDER BY ordinal',(run_id,n)))
                pages.append(Page(n,text,geom,blocks,tuple(json.loads(warnings))))
            if not pages: raise ValueError('Raw run has no pages')
            return tuple(pages)

    def source_for_run(self, run_id: str, info: ReaderInfo) -> Source:
        """Only reproduce raw runs created by the exact same reader identity."""
        with self.connect() as c:
            row = c.execute('SELECT sha256,reader,reader_version,engine,engine_version,contract_version,status FROM runs WHERE id=?', (run_id,)).fetchone()
        if row is None or row[1:] != (info.name, info.version, info.engine, info.engine_version, CONTRACT_VERSION, 'SUCCEEDED'):
            raise ValueError('Raw run reader identity or status mismatch')
        return self.source(row[0])
