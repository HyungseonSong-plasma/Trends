"""Exposed 69-page corpus product coverage, not independent source-code ground truth."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from core.character_observation_service import CharacterObservationService
from core.ingestion_service import IngestionService
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from reader.pdf_reader import PDFReader
from reader.character_observation import canonical,serialize

ROOT=Path(__file__).resolve().parents[1]
MANIFEST=ROOT/"rev04e05z_g1/manifest.json"
PRIOR=ROOT/"rev04e05z_r1b/result.json"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(record):
    return sha(canonical(record).encode("utf-8"))


def need(condition,message):
    if not condition:
        raise ValueError(message)


def raw_count(obs):
    detail=json.loads(obs.rawdict_json)
    return sum(len(s["chars"]) for b in detail["blocks"] for l in b.get("lines",[]) for s in l["spans"])


def analyze(r,obs):
    """Verify accepted structure and count explicit abstentions separately."""
    mapping=r.get("mapping")
    transport=mapping.get("transport") if mapping else None
    result={"transport_status":transport["status"] if transport else "NOT_EVALUATED",
            "transport_reason":transport["reason"] if transport else None,
            "mapping_status":mapping["mapping_status"] if mapping else "NOT_EVALUATED",
            "mapping_reason":mapping["reason"] if mapping else None,
            "correspondence_status":r["status"],"correspondence_reason":r["reason"],
            "native_trace_records":len(obs.trace_refs),"native_raw_chars":raw_count(obs),
            "operand_bytes":None,"operand_count":None,"known_code_occurrences":None,
            "mapped_code_occurrences":None,"unknown_code_occurrences":None,
            "unresolved_operand_bytes":None,"mapped_unicode_scalars":None,
            "linked_code_occurrences":len(r["links"]),"linked_trace_records":0,
            "unmatched_trace_records":len(r["unmatched_trace_refs"]),"font_reasons":{},
            "operand_reasons":{},"integrity":"PASS","integrity_errors":[]}
    def check(value,message):
        if not value:
            result["integrity_errors"].append(message)
    check(r["source_sha256"]==obs.source_sha256 and r["page"]==obs.page_number and
          r["engine_version"]==obs.engine_version,"SOURCE_IDENTITY")
    if r["observation"] is not None:
        check(r["observation"]==json.loads(serialize(obs)),"NATIVE_OBSERVATION_PARITY")
    else:
        check(r["status"]=="UNSUPPORTED","MISSING_NATIVE_OBSERVATION")
    trace={(t.span_index,t.char_index):t.codepoint for t in obs.trace_refs}
    spans=json.loads(obs.texttrace_json)
    check(len(trace)==len(obs.trace_refs),"DUPLICATE_NATIVE_REF")
    source={}
    if transport and transport["status"]=="CONDITIONAL_MATCH":
        rows=transport["rows"]
        result["operand_bytes"]=sum(x["byte_count"] for x in rows)
        result["operand_count"]=len(rows)
        visits={(v["slot"],canonical(v["path"]),tuple(v["stream"])) for v in transport["streams"]}
        check(len(visits)==len(transport["streams"]),"DUPLICATE_STREAM_VISIT")
        for row in rows:
            check((row["slot"],canonical(row["path"]),tuple(row["stream"])) in visits,"UNRESOLVED_STREAM_REF")
            check(len(bytes.fromhex(row["string_hex"]))==row["byte_count"],"OPERAND_BYTE_COUNT")
        if mapping["status"]=="OBSERVED":
            result.update(known_code_occurrences=0,mapped_code_occurrences=0,unknown_code_occurrences=0,
                          unresolved_operand_bytes=0,mapped_unicode_scalars=0)
            check([o["transport_row"] for o in mapping["operands"]]==list(range(len(rows))),"OPERAND_PARTITION")
            font_ids={tuple(f["font"]) for f in mapping["fonts"]}
            result["font_reasons"]=dict(Counter(f["reason"] for f in mapping["fonts"] if f["reason"]))
            result["operand_reasons"]=dict(Counter(o["reason"] for o in mapping["operands"] if o["reason"]))
            for op in mapping["operands"]:
                i=op["transport_row"]
                if not 0<=i<len(rows):
                    check(False,"INVALID_OPERAND_REF")
                    continue
                row=rows[i]
                raw=bytes.fromhex(row["string_hex"])
                check(op["string_hex"]==row["string_hex"] and op["font"]==row["font"] and
                      op["byte_count"]==len(raw) and tuple(op["font"]) in font_ids,"OPERAND_EVIDENCE")
                if op["status"]=="UNSUPPORTED":
                    check(not op["codes"],"UNSUPPORTED_PARTIAL_CODES")
                    result["unresolved_operand_bytes"]+=len(raw)
                    continue
                cursor=0
                for c in op["codes"]:
                    code=bytes.fromhex(c["source_code_hex"])
                    ref=(i,c["byte_offset"])
                    check(bool(code) and c["byte_offset"]==cursor and raw[cursor:cursor+len(code)]==code,
                          "CODE_BYTE_PARTITION")
                    cursor+=len(code)
                    check(ref not in source,"DUPLICATE_CODE_REF")
                    source[ref]=(c,row["render_mode"])
                    result["known_code_occurrences"]+=1
                    if c["status"]=="MAPPED":
                        result["mapped_code_occurrences"]+=1
                        result["mapped_unicode_scalars"]+=len(c["unicode_codepoints"])
                    elif c["status"]=="UNKNOWN":
                        check(c["unicode_codepoints"] is None,"UNKNOWN_CODE_INVENTED")
                        result["unknown_code_occurrences"]+=1
                    else:
                        check(False,"INVALID_CODE_STATUS")
                check(cursor==len(raw),"INCOMPLETE_CODE_PARTITION")
    seen_source=set()
    seen_trace=set()
    modes={0:(0,),1:(1,),2:(0,1),3:(3,)}
    for link in r["links"]:
        ref=tuple(link["source_ref"])
        check(ref in source and ref not in seen_source,"INVALID_LINK_SOURCE_REF")
        seen_source.add(ref)
        if ref not in source:
            continue
        code,mode=source[ref]
        check(link["source_code_hex"]==code["source_code_hex"] and
              link["unicode_codepoints"]==code["unicode_codepoints"],"LINK_CODE_EVIDENCE")
        check(tuple(ch["paint_type"] for ch in link["paint_channels"])==modes.get(mode),"LINK_MODE")
        for ch in link["paint_channels"]:
            cps=[]
            for tr in ch["trace_refs"]:
                key=tuple(tr)
                check(key in trace and key not in seen_trace,"INVALID_OR_REUSED_TRACE_REF")
                seen_trace.add(key)
                if key in trace:
                    cps.append(trace[key])
                    check(spans[key[0]]["type"]==ch["paint_type"],"LINK_PAINT_CHANNEL")
            check(cps==link["unicode_codepoints"],"LINK_UNICODE_SEQUENCE")
    result["linked_trace_records"]=len(seen_trace)
    if r["status"]=="CONDITIONAL_MATCH":
        check(seen_source==set(source) and seen_trace==set(trace),"INCOMPLETE_LINK_PARTITION")
        check(not r["unmatched_source_refs"] and not r["unmatched_trace_refs"] and
              not r["unresolved_operand_refs"],"ACCEPTED_UNRESOLVED_REFS")
    else:
        check(not r["links"],"UNACCEPTED_PARTIAL_LINKS")
    result["integrity"]="FAIL" if result["integrity_errors"] else "PASS"
    return result


def evaluate(root):
    manifest=json.loads(MANIFEST.read_text(encoding="utf-8"))
    prior=json.loads(PRIOR.read_text(encoding="utf-8"))
    pages=[]
    papers={}
    for ident,name,version,role,n,size,expected_sha in manifest["papers"]:
        data=(root/name).read_bytes()
        need(role=="generalization_check" and len(data)==size and sha(data)==expected_sha,"PINNED_SOURCE_DRIFT:"+ident)
        with TemporaryDirectory() as tmp:
            workspace=Path(tmp)
            store=LocalSourceStore(workspace/"sources")
            repo=SQLiteRepository(workspace/"db.sqlite")
            run=IngestionService(store,repo,PDFReader()).ingest(root/name)["run_id"]
            before=repo.read_pages(run)
            need(len(before)==n,"PAGE_COUNT_DRIFT:"+ident)
            svc=CharacterObservationService(store,repo)
            counts=Counter()
            for p in range(1,n+1):
                obs=svc.read_page(run,p)
                rec=svc.read_correspondence(run,p)
                stats=analyze(rec,obs)
                replay=svc.read_correspondence(run,p)
                stats.update(paper=ident,page=p,source_sha256=expected_sha,
                             replay="PASS" if canonical(rec)==canonical(replay) else "FAIL",
                             observation_sha256=digest(json.loads(serialize(obs))),
                             correspondence_sha256=digest(rec))
                accepted=(stats["transport_status"]=="CONDITIONAL_MATCH" and
                          stats["mapping_status"] in ("MAPPED","NOT_APPLICABLE") and
                          stats["correspondence_status"] in ("CONDITIONAL_MATCH","NOT_APPLICABLE") and
                          (stats["correspondence_status"]!="NOT_APPLICABLE" or
                           (stats["native_trace_records"]==0 and stats["operand_bytes"]==0)) and
                          stats["integrity"]=="PASS" and stats["replay"]=="PASS")
                stats["coverage"]="PASS" if accepted else "FAIL"
                pages.append(stats)
                counts.update({k:stats[k] for k in ("native_raw_chars","native_trace_records","linked_code_occurrences","linked_trace_records")})
                counts["pages"]+=1
                counts["accepted_pages"]+=int(accepted)
                print("G02_PAGE "+json.dumps(stats,sort_keys=True,ensure_ascii=True),flush=True)
            need(repo.read_pages(run)==before,"STORED_PAGES_MUTATED:"+ident)
            need(sha((root/name).read_bytes())==expected_sha,"SOURCE_MUTATED:"+ident)
            counts["prior_raw_chars"]=prior["paper_counts"][ident]["raw_chars"]
            counts["raw_count_match"]=int(counts["native_raw_chars"]==counts["prior_raw_chars"])
            papers[ident]=dict(counts)
    need(len(pages)==69 and len(papers)==3,"CORPUS_DENOMINATOR_DRIFT")
    total=Counter()
    for x in papers.values():
        total.update(x)
    statuses={k:dict(Counter(p[k] for p in pages)) for k in
              ("transport_status","mapping_status","correspondence_status","coverage","replay","integrity")}
    reasons={k:dict(Counter(p[k] for p in pages if p[k])) for k in
             ("transport_reason","mapping_reason","correspondence_reason")}
    for k in ("font_reasons","operand_reasons"):
        counts=Counter()
        for p in pages:
            counts.update(p[k])
        reasons[k]=dict(counts)
    gate=total["accepted_pages"]==69 and total["raw_count_match"]==3
    return {"revision":"REV-04G-G02-06F","status":"PASS" if gate else "FAIL",
            "scope":"EXPOSED_G1_69_PAGES_PRODUCT_SUPPORT_ONLY",
            "engine_version":pymupdf.VersionBind,"manifest_sha256":sha(MANIFEST.read_bytes()),
            "prior_result_sha256":sha(PRIOR.read_bytes()),"papers":papers,"totals":dict(total),
            "statuses":statuses,"reasons":reasons,"rows":pages,
            "original_lexical_completeness":"NOT_EVALUATED","independent_unicode_accuracy":"NOT_EVALUATED",
            "physical_glyph_identity":"NOT_EVALUATED","holdout":"NOT_EVALUATED",
            "general_acceptance":"BLOCKED","freeze":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    out=evaluate(args.pdf_root)
    args.output.write_text(json.dumps(out,indent=2,sort_keys=True,ensure_ascii=True),encoding="utf-8")
    print("G02_FINAL "+json.dumps({k:v for k,v in out.items() if k!="rows"},sort_keys=True),flush=True)
    raise SystemExit(0 if out["status"]=="PASS" else 1)


if __name__=="__main__":
    main()
