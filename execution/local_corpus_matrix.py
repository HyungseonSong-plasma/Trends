"""Page-balanced local 5/5/3 matrix, using only already-held PDF files."""
import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from verification.full_local_corpus import PLAN,FRESH_PLAN,eligible_papers,references,source_document,assess_page
from verification.full_local_checkpoint import atomic,context,read_record,summary
from verification.local_corpus_review import preflight
from verification.doclaynet_audit.runner import require
from verification.doclaynet_reference.runner import canonical,digest

MATRIX=PLAN.with_name("matrix_plan.json")


def load_matrix(plan,matrix):
    active={r[0]:r for r in eligible_papers(plan)}
    groups=matrix["groups"]
    require([g["id"] for g in groups]==["A","B","C"],"Matrix group identity drift")
    require([len(g["papers"]) for g in groups]==[5,5,3],"Matrix group size drift")
    ids=[i for g in groups for i in g["papers"]]
    require(len(ids)==len(set(ids)) and set(ids)==set(active),"Matrix partition overlap or omission")
    require(all(sum(active[i][4] for i in g["papers"])==g["pages"] for g in groups),"Group page count drift")
    return {g["id"]:[active[i] for i in g["papers"]] for g in groups}


def expected_rows(papers):
    return {(i,n):{"paper":i,"page":n,"role":"regression" if role=="regression" else "development","pdf_sha256":sha}
            for i,_,_,role,count,_,sha in papers for n in range(1,count+1)}


def page_path(root,key):
    return root/f"{key[0]}-{key[1]:04d}.json"


def setup(root):
    plan=json.loads(PLAN.read_text())
    matrix=json.loads(MATRIX.read_text())
    groups=load_matrix(plan,matrix)
    refs=references(plan)
    controls=json.loads(FRESH_PLAN.read_text())["controls"]
    conf=context(plan,refs,controls)
    ctx=digest(canonical(conf))
    root.mkdir(parents=True,exist_ok=True)
    header=root/"matrix-context.json"
    identity={"matrix_sha256":digest(MATRIX.read_bytes()),"evaluation_context":conf}
    if header.exists():
        require(header.read_bytes()==canonical(identity),"Matrix context changed")
    else:
        require(not list(root.iterdir()),"Matrix directory lacks context")
        atomic(header,identity)
    for group in groups:
        (root/group).mkdir(exist_ok=True)
    require(all(p.name in (*groups,"matrix-context.json","summary.json","summary.tmp") for p in root.iterdir()),"Unexpected matrix file")
    return plan,groups,refs,controls,conf,ctx


def collect_group(root,papers,refs,ctx):
    expected=expected_rows(papers)
    valid={page_path(root,k) for k in expected}
    require(all(p in valid or p.suffix==".tmp" for p in root.iterdir()),"Unexpected group checkpoint file")
    return {k:read_record(page_path(root,k),ctx,row,refs.get(k)) for k,row in expected.items() if page_path(root,k).exists()}


def seed_checkpoints(root,seed,groups,refs,conf,ctx):
    require((seed/"context.json").read_bytes()==canonical(conf),"Seed context mismatch")
    imported=0
    allowed={page_path(seed,k) for papers in groups.values() for k in expected_rows(papers)}
    require(all(p in allowed or p.name in ("context.json","summary.json") or p.suffix==".tmp" for p in seed.iterdir()),"Unknown seed checkpoint")
    for group,papers in groups.items():
        for key,expected in expected_rows(papers).items():
            src=page_path(seed,key)
            if not src.exists():
                continue
            row=read_record(src,ctx,expected,refs.get(key))
            dst=page_path(root/group,key)
            if dst.exists():
                require(read_record(dst,ctx,expected,refs.get(key))==row,"Conflicting seed page")
            else:
                atomic(dst,{"context_sha256":ctx,"row_sha256":digest(canonical(row)),"row":row})
                imported+=1
    return imported


def work(pdf_root,root,group,max_new_pages,max_seconds):
    plan,groups,refs,controls,conf,ctx=setup(root)
    papers=groups[group]
    preflight(pdf_root,{"papers":papers})
    folder=root/group
    done=collect_group(folder,papers,refs,ctx)
    expected=expected_rows(papers)
    start=time.monotonic()
    added=0
    for ident,name,version,role,count,size,sha in papers:
        if added>=max_new_pages or time.monotonic()-start>=max_seconds:
            break
        if all((ident,n) in done for n in range(1,count+1)):
            continue
        path=pdf_root/name
        for native in source_document(path,ident,count):
            key=(ident,native.page)
            if key in done:
                continue
            if added>=max_new_pages or time.monotonic()-start>=max_seconds:
                break
            opaque=digest(canonical([ident,native.page,sha]))
            result=assess_page(replace(native,paper=opaque),controls,refs.get(key))
            require(path.stat().st_size==size and digest(path.read_bytes())==sha,"PDF changed during matrix execution")
            row={**expected[key],**result}
            atomic(page_path(folder,key),{"context_sha256":ctx,"row_sha256":digest(canonical(row)),"row":row})
            done[key]=row
            added+=1
            print(json.dumps({"group":group,"page":list(key),"processed_pages":len(done),"new_pages":added},sort_keys=True),flush=True)
    return {"group":group,"new_pages":added,"processed_pages":len(done),"expected_pages":len(expected),"complete":len(done)==len(expected)}


def merge(root):
    plan,groups,refs,controls,conf,ctx=setup(root)
    combined={}
    statuses={}
    for group,papers in groups.items():
        rows=collect_group(root/group,papers,refs,ctx)
        require(not set(combined)&set(rows),"Duplicate matrix page")
        combined.update(rows)
        expected=expected_rows(papers)
        group_report=summary(list(rows.values()),plan,ctx)
        statuses[group]={"papers":[r[0] for r in papers],"processed_pages":len(rows),"expected_pages":len(expected),
                         "complete":set(rows)==set(expected),"totals":group_report["totals"]}
    expected=expected_rows(eligible_papers(plan))
    require(set(combined)<=set(expected),"Unknown matrix page")
    out=summary([combined[k] for k in sorted(combined)],plan,ctx)
    require(out["complete"]==all(s["complete"] for s in statuses.values()),"Matrix completion drift")
    out.update(revision="R1D22-FULL-FIX03-MATRIX",matrix_sha256=digest(MATRIX.read_bytes()),groups=statuses,
               page_evidence_sha256=digest(canonical([[*k,digest(canonical(v))] for k,v in sorted(combined.items())])))
    atomic(root/"summary.json",out)
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("--checkpoint-dir",type=Path,required=True)
    p.add_argument("--seed-checkpoints",type=Path)
    p.add_argument("--group",choices=("A","B","C","all"),default="all")
    p.add_argument("--max-new-pages",type=int,default=10,help="Per group")
    p.add_argument("--max-seconds",type=int,default=35,help="Soft per-group time budget; finish a started page")
    p.add_argument("--workers",type=int,choices=(1,2,3),default=3)
    p.add_argument("--merge-only",action="store_true")
    a=p.parse_args()
    require(a.max_new_pages>0 and a.max_seconds>0,"Invalid batch budget")
    plan,groups,refs,controls,conf,ctx=setup(a.checkpoint_dir)
    if a.seed_checkpoints:
        print(json.dumps({"seeded_pages":seed_checkpoints(a.checkpoint_dir,a.seed_checkpoints,groups,refs,conf,ctx)}),flush=True)
    if not a.merge_only:
        chosen=list(groups) if a.group=="all" else [a.group]
        with ProcessPoolExecutor(max_workers=min(a.workers,len(chosen))) as pool:
            tasks=[pool.submit(work,a.pdf_root,a.checkpoint_dir,g,a.max_new_pages,a.max_seconds) for g in chosen]
            for task in tasks:
                print(json.dumps(task.result(),sort_keys=True),flush=True)
    print(json.dumps(merge(a.checkpoint_dir),sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
