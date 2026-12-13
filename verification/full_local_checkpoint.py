"""Resumable, bounded local execution of the unchanged full-corpus diagnostic."""
import argparse
import json
import os
import sys
from collections import Counter,defaultdict
from dataclasses import replace
from pathlib import Path

from verification.full_local_corpus import PLAN,FRESH_PLAN,eligible_papers,references,source_document,assess_page
from verification.local_corpus_review import preflight
from verification.doclaynet_audit.runner import require
from verification.doclaynet_reference.runner import canonical,digest


def atomic(path,obj):
    temp=path.with_suffix(".tmp")
    with temp.open("wb") as f:
        f.write(canonical(obj))
        f.flush()
        os.fsync(f.fileno())
    temp.replace(path)


def context(plan,refs,controls):
    import pymupdf
    root=PLAN.parents[2]
    files=[]
    for directory in ("verification","document","reader","core"):
        for p in sorted((root/directory).rglob("*.py")):
            files.append([str(p.relative_to(root)),digest(p.read_bytes())])
    return {"plan_sha256":digest(PLAN.read_bytes()),"reference_sha256":digest(canonical([[*k,v] for k,v in sorted(refs.items())])),
            "controls":controls,"implementation_sha256":digest(canonical(files)),
            "python":sys.version,"pymupdf":pymupdf.VersionBind}


def read_record(path,ctx,expected,ref):
    raw=path.read_bytes()
    obj=json.loads(raw)
    require(raw==canonical(obj),"Noncanonical checkpoint")
    require(obj["context_sha256"]==ctx,"Checkpoint context drift")
    row=obj["row"]
    require(digest(canonical(row))==obj["row_sha256"],"Checkpoint row digest mismatch")
    require(all(row[k]==v for k,v in expected.items()),"Checkpoint page identity drift")
    require(set(row["stages"])=={"D3","D4","INTEGRATED"},"Checkpoint stage roster drift")
    require(row["annotation_status"]==("NOT_ANNOTATED" if ref is None else "COMPLETE_DRAFT"),"Checkpoint reference status drift")
    for stage in row["stages"].values():
        require(type(stage["candidates"]) is int and stage["candidates"]>=0,"Invalid checkpoint candidate count")
        if ref is None:
            require(stage["evaluation"]=="NOT_EVALUATED" and "matched" not in stage,"Unannotated page scored")
        else:
            ids={r["region_id"] for r in ref["refs"]}
            require(stage["evaluation"]=="DRAFT_DIAGNOSTIC" and stage["annotations"]==len(ids),"Checkpoint denominator drift")
            require(set(stage["matched_ids"])|set(stage["unmatched_ids"])==ids and not set(stage["matched_ids"])&set(stage["unmatched_ids"]),"Checkpoint match roster drift")
            require(0<=stage["matched"]==len(stage["matched_ids"])<=stage["covered"]<=len(ids),"Checkpoint match count drift")
    return row


def summary(rows,plan,ctx):
    totals=defaultdict(Counter)
    papers=defaultdict(lambda:defaultdict(Counter))
    for r in rows:
        for name,s in r["stages"].items():
            c={"pages":1,"candidates":s["candidates"]}
            if s["evaluation"]=="DRAFT_DIAGNOSTIC":
                c.update(annotated_pages=1,annotated_candidates=s["candidates"],**{k:s[k] for k in ("annotations","covered","matched")})
            else:
                c.update(unannotated_pages=1,unannotated_candidates=s["candidates"])
            totals[name].update(c)
            papers[r["paper"]][name].update(c)
    e=plan["expected"]
    complete=len(rows)==e["development_regression_pages"]
    if complete:
        for t in totals.values():
            require(t["annotated_pages"]==e["annotated_pages"] and t["annotations"]==e["draft_equations"] and t["unannotated_pages"]==e["unannotated_pages"],"Final denominator drift")
    return {"revision":"R1D22-FULL-FIX02","context_sha256":ctx,"complete":complete,"processed_pages":len(rows),
            "expected_pages":e["development_regression_pages"],"totals":totals,"by_paper":papers,
            "scope":"EXPOSED_DEVELOPMENT_AND_REGRESSION","holdout_access":False,"external_acquisition":False,
            "raw_pdf_export":False,"reference_review":"NOT_EVALUATED","adoption":"BLOCKED",
            "generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","default_changed":False}


def run_batch(root,checkpoint,max_new_pages):
    require(type(max_new_pages) is int and max_new_pages>0,"Invalid batch size")
    plan=json.loads(PLAN.read_text())
    active=eligible_papers(plan)
    preflight(root,{"papers":active})
    refs=references(plan)
    controls=json.loads(FRESH_PLAN.read_text())["controls"]
    conf=context(plan,refs,controls)
    ctx=digest(canonical(conf))
    checkpoint.mkdir(parents=True,exist_ok=True)
    header=checkpoint/"context.json"
    if header.exists():
        require(header.read_bytes()==canonical(conf),"Checkpoint execution context changed")
    else:
        require(not list(checkpoint.iterdir()),"Checkpoint directory lacks context")
        atomic(header,conf)
    expected={}
    for ident,name,version,role,count,size,sha in active:
        for n in range(1,count+1):
            expected[ident,n]={"paper":ident,"page":n,"role":"regression" if role=="regression" else "development","pdf_sha256":sha}
    def location(key):
        return checkpoint/f"{key[0]}-{key[1]:04d}.json"
    valid_paths={location(k) for k in expected}
    require(all(p in valid_paths or p.name in ("context.json","summary.json") or p.suffix==".tmp" for p in checkpoint.iterdir()),"Unexpected checkpoint file")
    done={k:read_record(location(k),ctx,row,refs.get(k)) for k,row in expected.items() if location(k).exists()}
    added=0
    # Stable original document/page order; completed pages are never re-evaluated.
    for ident,name,version,role,count,size,sha in active:
        if added>=max_new_pages:
            break
        if all((ident,n) in done for n in range(1,count+1)):
            continue
        path=root/name
        for native in source_document(path,ident,count):
            key=(ident,native.page)
            if key in done:
                continue
            opaque=digest(canonical([ident,native.page,sha]))
            result=assess_page(replace(native,paper=opaque),controls,refs.get(key))
            require(path.stat().st_size==size and digest(path.read_bytes())==sha,"PDF changed during execution")
            row={**expected[key],**result}
            atomic(location(key),{"context_sha256":ctx,"row_sha256":digest(canonical(row)),"row":row})
            done[key]=row
            added+=1
            atomic(checkpoint/"summary.json",summary(list(done.values()),plan,ctx))
            print(json.dumps({"page":list(key),"processed_pages":len(done),"new_pages":added},sort_keys=True),flush=True)
            if added>=max_new_pages:
                break
    report=summary(list(done.values()),plan,ctx)
    atomic(checkpoint/"summary.json",report)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("existing_pdf_root",type=Path)
    p.add_argument("--checkpoint-dir",type=Path,required=True)
    p.add_argument("--max-new-pages",type=int,default=1)
    a=p.parse_args()
    print(json.dumps(run_batch(a.existing_pdf_root,a.checkpoint_dir,a.max_new_pages),sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
