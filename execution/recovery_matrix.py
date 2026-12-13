"""Replay every original page and evaluate one frozen recovery profile, locally."""
import argparse
import json
import time
import zipfile
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from execution.local_corpus_matrix import MATRIX,load_matrix,expected_rows,page_path
from verification.full_local_corpus import PLAN as CORPUS,FRESH_PLAN,eligible_papers,references,source_document,proposals
from verification.full_local_checkpoint import atomic,context,read_record
from verification.local_corpus_review import preflight
from verification.local_proposal_recovery import additions
from verification.local_recovery_screening import select_additions,union
from verification.doclaynet_bands.runner import evaluate
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=CORPUS.parent.parent/"rev04e05z_r1d26_local/matrix_plan.json"


def inputs(archive,report):
    plan=json.loads(PLAN.read_text())
    corpus=json.loads(CORPUS.read_text())
    groups=load_matrix(corpus,json.loads(MATRIX.read_text()))
    refs=references(corpus)
    controls=json.loads(FRESH_PLAN.read_text())["controls"]
    require(digest(archive.read_bytes())==plan["prior_evidence_sha256"],"Prior matrix archive drift")
    require(digest(report.read_bytes())==plan["screening_report_sha256"],"Screening report drift")
    prior=json.loads(report.read_text())
    profile=plan["selection"]
    require(prior["selected"]["config"]==profile and prior["selected"]["matched"]==22 and not prior["selected"]["lost"],"Selected profile drift")
    targets={(p["paper"],p["page"]):p["trials"][profile["id"]] for p in prior["pages"]}
    old={}
    with zipfile.ZipFile(archive) as z:
        expected={f"{g}/{i}-{n:04d}.json":(i,n,row) for g,papers in groups.items() for (i,n),row in expected_rows(papers).items()}
        require(len(z.namelist())==len(set(z.namelist())) and set(z.namelist())==set(expected)|{"matrix-context.json","summary.json"},"Prior matrix roster drift")
        summary=json.loads(z.read("summary.json"))
        ctx=summary["context_sha256"]
        require(summary["complete"] and summary["processed_pages"]==316,"Prior matrix incomplete")
        for member,(i,n,row) in expected.items():
            raw=z.read(member)
            saved=json.loads(raw)
            require(raw==canonical(saved) and saved["context_sha256"]==ctx,"Prior checkpoint context drift")
            r=saved["row"]
            require(digest(canonical(r))==saved["row_sha256"] and all(r[k]==v for k,v in row.items()),"Prior checkpoint identity drift")
            old[i,n]=r
        require(digest(canonical([[*k,digest(canonical(v))] for k,v in sorted(old.items())]))==summary["page_evidence_sha256"],"Prior evidence digest drift")
    conf={"source":context(corpus,refs,controls),"plan_sha256":digest(PLAN.read_bytes()),
          "implementation_sha256":digest(Path(__file__).read_bytes()),"prior_evidence_sha256":plan["prior_evidence_sha256"],
          "screening_report_sha256":plan["screening_report_sha256"],"profile":profile}
    return plan,groups,refs,controls,profile,targets,old,conf


def verify_base(base,old):
    for name,qs in base.items():
        require(digest(canonical(qs))==old["stages"][name]["candidate_sha256"] and len(qs)==old["stages"][name]["candidates"],"Exact baseline candidate replay mismatch")


def assess(page,ref,old,controls,profile,target=None):
    base=proposals(page,controls)
    verify_base(base,old)
    selected=select_additions(page,additions(page,controls,base),profile)
    qs,counts=union(base["INTEGRATED"],selected)
    require(qs[:len(base["INTEGRATED"])]==base["INTEGRATED"],"Baseline proposal removed")
    row={"paper":old["paper"],"page":old["page"],"role":old["role"],"pdf_sha256":old["pdf_sha256"],
         "prior_row_sha256":digest(canonical(old)),"baseline_replay":"EXACT",
         "annotation_status":old["annotation_status"],"baseline_candidates":len(base["INTEGRATED"]),
         "candidates":len(qs),"candidate_sha256":digest(canonical(qs)),"added":len(qs)-len(base["INTEGRATED"]),
         "channel_additions":counts}
    require(sum(counts.values())==row["added"],"Additions count drift")
    if ref is None:
        require(target is None and old["annotation_status"]=="NOT_ANNOTATED","Unannotated scope drift")
        row["evaluation"]="NOT_EVALUATED"
    else:
        require(ref["points"]==[page.width,page.height] and ref["rotation"]==0,"Reference frame drift")
        prior,_=evaluate(ref["refs"],base["INTEGRATED"])
        require(sorted(prior["matched_ids"])==old["stages"]["INTEGRATED"]["matched_ids"] and prior["covered"]==old["stages"]["INTEGRATED"]["covered"],"Baseline match replay drift")
        after,_=evaluate(ref["refs"],qs)
        ids=after["matched_ids"]
        row.update(evaluation="DRAFT_DIAGNOSTIC",annotations=len(ref["refs"]),baseline_matched=prior["matched"],
                   covered=after["covered"],matched=after["matched"],matched_ids=sorted(ids),
                   lost=sorted(prior["matched_ids"]-ids),gained=sorted(ids-prior["matched_ids"]),
                   unmatched_ids=sorted({r["region_id"] for r in ref["refs"]}-ids))
        require(row["matched"]>=prior["matched"] and row["covered"]>=prior["covered"],"Additive matching count regression")
        if target is not None:
            require(row["candidates"]==target["candidates"] and row["matched_ids"]==target["matched_ids"] and row["lost"]==target["lost"],"R1D25 selected trial replay drift")
    return row


def setup(root,conf,groups):
    root.mkdir(parents=True,exist_ok=True)
    path=root/"context.json"
    if path.exists():
        require(path.read_bytes()==canonical(conf),"Recovery matrix context drift")
    else:
        require(not list(root.iterdir()),"Nonempty unpinned checkpoint directory")
        atomic(path,conf)
    for g in groups:
        (root/g).mkdir(exist_ok=True)
    return digest(canonical(conf))


def collect(folder,papers,old,ctx):
    expected=expected_rows(papers)
    require(all(p in {page_path(folder,k) for k in expected} or p.suffix==".tmp" for p in folder.iterdir()),"Unknown group checkpoint")
    done={}
    for k,r in expected.items():
        path=page_path(folder,k)
        if not path.exists():
            continue
        raw=path.read_bytes()
        obj=json.loads(raw)
        row=obj["row"]
        require(raw==canonical(obj) and obj["context_sha256"]==ctx and obj["row_sha256"]==digest(canonical(row)),"Checkpoint integrity drift")
        require(all(row[key]==v for key,v in r.items()) and row["prior_row_sha256"]==digest(canonical(old[k])) and row["baseline_replay"]=="EXACT","Checkpoint identity drift")
        require(row["baseline_candidates"]==old[k]["stages"]["INTEGRATED"]["candidates"] and row["candidates"]==row["baseline_candidates"]+row["added"] and row["added"]>=0 and sum(row["channel_additions"].values())==row["added"],"Checkpoint candidate accounting drift")
        if old[k]["annotation_status"]=="NOT_ANNOTATED":
            require(row["evaluation"]=="NOT_EVALUATED" and "matched" not in row,"Unannotated page scored")
        else:
            before=set(old[k]["stages"]["INTEGRATED"]["matched_ids"])
            ids=set(row["matched_ids"])
            missing=set(row["unmatched_ids"])
            require(row["evaluation"]=="DRAFT_DIAGNOSTIC" and row["annotations"]==old[k]["stages"]["INTEGRATED"]["annotations"]==len(ids|missing) and not ids&missing,"Reference denominator drift")
            require(row["matched"]==len(ids)<=row["covered"]<=row["annotations"] and row["baseline_matched"]==len(before) and row["lost"]==sorted(before-ids) and row["gained"]==sorted(ids-before),"Checkpoint match accounting drift")
        done[k]=row
    return done


def worker(args):
    root,pdf_root,archive,report,g,limit,seconds=args
    plan,groups,refs,controls,profile,targets,old,conf=inputs(archive,report)
    ctx=setup(root,conf,groups)
    papers=groups[g]
    preflight(pdf_root,{"papers":papers})
    done=collect(root/g,papers,old,ctx)
    start=time.monotonic()
    added=0
    for ident,name,version,role,count,size,sha in papers:
        if added>=limit or time.monotonic()-start>=seconds:
            break
        if all((ident,n) in done for n in range(1,count+1)):
            continue
        path=pdf_root/name
        for p in source_document(path,ident,count):
            k=(ident,p.page)
            if k in done:
                continue
            if added>=limit or time.monotonic()-start>=seconds:
                break
            page=replace(p,paper=digest(canonical([ident,p.page,sha])))
            row=assess(page,refs.get(k),old[k],controls,profile,targets.get(k))
            require(path.stat().st_size==size and digest(path.read_bytes())==sha,"PDF changed during evaluation")
            atomic(page_path(root/g,k),{"context_sha256":ctx,"row_sha256":digest(canonical(row)),"row":row})
            done[k]=row
            added+=1
            print(json.dumps({"group":g,"page":list(k),"processed_pages":len(done),"new_pages":added}),flush=True)
    return len(done)


def aggregate(rows):
    t=Counter()
    channels=Counter()
    lost=[]
    gained=[]
    unmatched=[]
    for r in rows:
        t.update(pages=1,candidates=r["candidates"],baseline_candidates=r["baseline_candidates"],added=r["added"])
        channels.update(r["channel_additions"])
        if r["evaluation"]=="DRAFT_DIAGNOSTIC":
            t.update(annotated_pages=1,annotated_candidates=r["candidates"],annotated_baseline_candidates=r["baseline_candidates"],
                     **{k:r[k] for k in ("annotations","baseline_matched","covered","matched")})
            lost.extend(r["lost"])
            gained.extend(r["gained"])
            unmatched.extend(r["unmatched_ids"])
        else:
            t.update(unannotated_pages=1,unannotated_candidates=r["candidates"])
    return {"counts":dict(t),"channel_additions":dict(channels),"lost":sorted(lost),"gained":sorted(gained),"unmatched":sorted(unmatched)}


def merge(root,archive,report):
    plan,groups,refs,controls,profile,targets,old,conf=inputs(archive,report)
    ctx=setup(root,conf,groups)
    all_rows={}
    status={}
    for g,papers in groups.items():
        rows=collect(root/g,papers,old,ctx)
        require(not set(rows)&set(all_rows),"Duplicate matrix page")
        all_rows.update(rows)
        status[g]={"processed":len(rows),"expected":len(expected_rows(papers)),**aggregate(rows.values())}
    out=aggregate(all_rows.values())
    complete=set(all_rows)==set(old)
    if complete:
        t=out["counts"]
        require(t["pages"]==316 and t["annotated_pages"]==102 and t["annotations"]==241 and t["unannotated_pages"]==214 and t["baseline_matched"]==233 and t["baseline_candidates"]==89465,"Full matrix denominator drift")
    success=complete and out["counts"].get("matched")==241 and not out["lost"]
    by_paper={i:aggregate(r for (p,n),r in all_rows.items() if i==p) for i in sorted({k[0] for k in all_rows})}
    result={"revision":plan["revision"],"context_sha256":ctx,"complete":complete,"target":"MET" if success else ("NOT_MET" if complete else "NOT_EVALUATED"),
            "processed_pages":len(all_rows),"expected_pages":len(old),"profile":profile,"groups":status,"by_paper":by_paper,
            **out,"page_evidence_sha256":digest(canonical([[*k,digest(canonical(v))] for k,v in sorted(all_rows.items())])),
            "scope":"EXPOSED_DEVELOPMENT_ONLY","reference_review":"NOT_EVALUATED","adoption":"BLOCKED",
            "classification":"NOT_EVALUATED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "holdout_access":False,"external_acquisition":False,"raw_pdf_export":False,"default_changed":False}
    atomic(root/"summary.json",result)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("prior_archive",type=Path)
    p.add_argument("screening_report",type=Path)
    p.add_argument("--checkpoint-dir",type=Path,required=True)
    p.add_argument("--group",choices=("all","A","B","C"),default="all")
    p.add_argument("--max-new-pages",type=int,default=10)
    p.add_argument("--max-seconds",type=int,default=35)
    p.add_argument("--workers",type=int,choices=(1,2,3),default=3)
    p.add_argument("--merge-only",action="store_true")
    a=p.parse_args()
    require(a.max_new_pages>0 and a.max_seconds>0,"Invalid batch limits")
    plan,groups,refs,controls,profile,targets,old,conf=inputs(a.prior_archive,a.screening_report)
    setup(a.checkpoint_dir,conf,groups)
    if not a.merge_only:
        chosen=list(groups) if a.group=="all" else [a.group]
        with ProcessPoolExecutor(max_workers=min(a.workers,len(chosen))) as pool:
            list(pool.map(worker,[(a.checkpoint_dir,a.pdf_root,a.prior_archive,a.screening_report,g,a.max_new_pages,a.max_seconds) for g in chosen]))
    print(json.dumps(merge(a.checkpoint_dir,a.prior_archive,a.screening_report),sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
