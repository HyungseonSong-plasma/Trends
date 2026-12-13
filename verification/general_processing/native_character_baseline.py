"""Native observation preservation gate, not original PDF character accuracy."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pymupdf
from reader.character_observation import canonical,encode,serialize
from reader.pdf_reader import PDFReader
from core.character_observation_service import CharacterObservationService
from core.ingestion_service import IngestionService
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from .character_occurrence_audit import run as authored_audit

ROOT=Path(__file__).resolve().parents[1]
MANIFEST=ROOT/"rev04e05z_g1/manifest.json"
PRIOR=ROOT/"rev04e05z_r1b/result.json"
DEFERRED=ROOT/"general_processing/g02_final_attempt03_ci_evidence.json"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(canonical(value).encode("utf-8"))


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def raw_count(detail):
    return sum(len(s["chars"]) for b in detail["blocks"] for l in b.get("lines",()) for s in l["spans"])


def compare_page(page,record,source_sha):
    # Call public MuPDF APIs directly, independently of the product adapter.
    flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    raw=page.get_text("rawdict",flags=flags,sort=False)
    strict=page.get_text("rawdict",flags=flags & ~(pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE |
                                                    pymupdf.TEXT_USE_GID_FOR_UNKNOWN_UNICODE),sort=False)
    trace=page.get_texttrace()
    expected=[]
    for si,span in enumerate(trace):
        for ci,c in enumerate(span["chars"]):
            cp,gid=c[:2]
            category=("REPLACEMENT_OR_LITERAL" if cp==0xfffd else
                      "INVALID_CODEPOINT" if not 0<=cp<=0x10ffff or 0xd800<=cp<=0xdfff else
                      "OBSERVED_UNVERIFIED")
            expected.append((si,ci,cp,gid,category))
    refs=[(r.span_index,r.char_index,r.codepoint,r.glyph_id,r.mapping_status) for r in record.trace_refs]
    checks={
        "identity":record.source_sha256==source_sha and record.page_number==page.number+1 and
                   record.engine_version==pymupdf.VersionBind and record.schema_version=="1.0",
        "rawdict_exact":record.rawdict_json==canonical(encode(raw)),
        "strict_rawdict_exact":record.strict_rawdict_json==canonical(encode(strict)),
        "texttrace_exact":record.texttrace_json==canonical(encode(trace)),
        "trace_ref_exact":refs==expected and len({r[:2] for r in refs})==len(refs),
        "serialization_roundtrip":canonical(json.loads(serialize(record)))==serialize(record)}
    return {"checks":checks,"raw_chars":raw_count(raw),"strict_chars":raw_count(strict),
            "trace_records":len(expected),"trace_categories":dict(Counter(r[-1] for r in expected)),
            "trace_paint_records":dict(Counter(str(s["type"]) for s in trace for _ in s["chars"])),
            "rawdict_sha256":digest(encode(raw)),"strict_sha256":digest(encode(strict)),
            "trace_sha256":digest(encode(trace)),"trace_ref_sha256":digest(expected)}


def evaluate(root):
    need(pymupdf.VersionBind=="1.26.7","ENGINE_DRIFT")
    manifest=json.loads(MANIFEST.read_text(encoding="utf-8"))
    prior=json.loads(PRIOR.read_text(encoding="utf-8"))
    deferred=json.loads(DEFERRED.read_text(encoding="utf-8"))
    authored=authored_audit()
    known=authored["known_cases"]
    # Acknowledge the existing independent authored-source failure; do not
    # convert it to PASS by treating native observations as source truth.
    authored_preserved=(authored["status"]=="FAIL" and known==6 and
                        authored["rawdict_pass_cases"]==5 and authored["trace_pass_cases"]==6 and
                        authored["prior_unicode_scope_status"]=="PASS" and
                        all(all(c["checks"].values()) for c in authored["cases"]))
    pages=[]
    papers={}
    for ident,name,version,role,n,size,expected_sha in manifest["papers"]:
        path=root/name
        data=path.read_bytes()
        need(role=="generalization_check" and len(data)==size and sha(data)==expected_sha,"SOURCE_DRIFT:"+ident)
        with TemporaryDirectory() as tmp:
            workspace=Path(tmp)
            store=LocalSourceStore(workspace/"sources")
            repo=SQLiteRepository(workspace/"db.sqlite")
            run=IngestionService(store,repo,PDFReader()).ingest(path)["run_id"]
            before=repo.read_pages(run)
            need(len(before)==n,"PAGE_COUNT_DRIFT:"+ident)
            svc=CharacterObservationService(store,repo)
            counts=Counter()
            with pymupdf.open(stream=data,filetype="pdf") as doc:
                need(len(doc)==n,"NATIVE_PAGE_COUNT_DRIFT:"+ident)
                for p in range(1,n+1):
                    obs=svc.read_page(run,p)
                    row=compare_page(doc[p-1],obs,expected_sha)
                    row["checks"]["replay_exact"]=obs==svc.read_page(run,p)
                    row.update(paper=ident,page=p,source_sha256=expected_sha,
                               status="PASS" if all(row["checks"].values()) else "FAIL")
                    pages.append(row)
                    counts.update({k:row[k] for k in ("raw_chars","strict_chars","trace_records")})
                    counts["pages"]+=1
                    counts["pass_pages"]+=int(row["status"]=="PASS")
                    print("NATIVE_PAGE "+json.dumps(row,sort_keys=True),flush=True)
            need(repo.read_pages(run)==before,"STORAGE_MUTATED:"+ident)
            need(sha(path.read_bytes())==expected_sha,"SOURCE_MUTATED:"+ident)
            counts["prior_raw_chars"]=prior["paper_counts"][ident]["raw_chars"]
            counts["prior_trace_records"]=deferred["papers"][ident]["native_trace_records"]
            counts["historical_count_match"]=int(counts["raw_chars"]==counts["prior_raw_chars"] and
                                                 counts["trace_records"]==counts["prior_trace_records"])
            papers[ident]=dict(counts)
    need(len(pages)==69 and len(papers)==3,"DENOMINATOR_DRIFT")
    totals=Counter()
    categories=Counter()
    for p in papers.values():
        totals.update(p)
    for row in pages:
        categories.update(row["trace_categories"])
    passed=(totals["pass_pages"]==69 and totals["historical_count_match"]==3 and
            totals["raw_chars"]>0 and totals["trace_records"]>0 and authored_preserved)
    return {"revision":"REV-04G-G02-NATIVE-01","platform":sys.platform,
            "engine_version":pymupdf.VersionBind,"status":"PASS" if passed else "FAIL",
            "scope":"MUPDF_NATIVE_OUTPUT_PRESERVATION_ONLY","totals":dict(totals),
            "trace_categories":dict(categories),"papers":papers,"rows":pages,
            "authored_source_occurrence":{"status":authored["status"],"known_cases":known,
                "rawdict_pass_cases":authored["rawdict_pass_cases"],"trace_pass_cases":authored["trace_pass_cases"],
                "unknown_mapping_accuracy":authored["unknown_mapping_accuracy"],"preserved":authored_preserved},
            "original_lexical_completeness":"NOT_EVALUATED","independent_unicode_accuracy":"NOT_EVALUATED",
            "deferred_source_correspondence":{"status":"FAIL","accepted_pages":11,"pages":69},
            "general_source_acceptance":"BLOCKED","product_changed":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_root",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    result=evaluate(a.pdf_root)
    a.output.write_text(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=True),encoding="utf-8")
    print("NATIVE_FINAL "+json.dumps({k:v for k,v in result.items() if k!="rows"},sort_keys=True),flush=True)
    raise SystemExit(0 if result["status"]=="PASS" else 1)


if __name__=="__main__":
    main()
