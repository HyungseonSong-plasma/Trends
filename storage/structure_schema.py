"""Additive SQLite schema v3. Owned by the structured-document repository."""
STRUCTURE_DDL = '''
CREATE TABLE structure_runs(
 id TEXT PRIMARY KEY, raw_run_id TEXT NOT NULL REFERENCES runs(id),
 parser TEXT NOT NULL, parser_version TEXT NOT NULL, contract_version TEXT NOT NULL,
 configuration_json TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
 status TEXT NOT NULL CHECK(status IN ('RUNNING','SUCCEEDED','FAILED')),
 issues_json TEXT NOT NULL DEFAULT '[]', error TEXT);
CREATE TABLE document_objects(
 structure_run_id TEXT NOT NULL REFERENCES structure_runs(id), object_id TEXT NOT NULL,
 kind TEXT NOT NULL, parent_id TEXT, ordinal INTEGER NOT NULL CHECK(ordinal>=0), label TEXT, text TEXT,
 PRIMARY KEY(structure_run_id,object_id),
 FOREIGN KEY(structure_run_id,parent_id) REFERENCES document_objects(structure_run_id,object_id) DEFERRABLE INITIALLY DEFERRED);
CREATE UNIQUE INDEX document_sibling_order ON document_objects(structure_run_id,COALESCE(parent_id,''),ordinal);
CREATE INDEX document_kind ON document_objects(structure_run_id,kind);
CREATE TABLE source_locations(
 structure_run_id TEXT NOT NULL, object_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
 page INTEGER NOT NULL CHECK(page>0), bbox_json TEXT NOT NULL, block_ordinals_json TEXT NOT NULL,
 PRIMARY KEY(structure_run_id,object_id,ordinal),
 FOREIGN KEY(structure_run_id,object_id) REFERENCES document_objects(structure_run_id,object_id));
CREATE INDEX structure_raw_run ON structure_runs(raw_run_id,status);
'''

# Additive schema v4: exact local provenance. No changes to prior tables.
EVIDENCE_DDL = """
CREATE TABLE structure_evidence(
 structure_run_id TEXT PRIMARY KEY REFERENCES structure_runs(id),
 manifest_json TEXT NOT NULL, sha256 TEXT NOT NULL);
CREATE TABLE structure_page_evidence(
 structure_run_id TEXT NOT NULL REFERENCES structure_evidence(structure_run_id),
 page INTEGER NOT NULL CHECK(page>0), record_zlib BLOB NOT NULL, sha256 TEXT NOT NULL,
 PRIMARY KEY(structure_run_id,page));
"""
