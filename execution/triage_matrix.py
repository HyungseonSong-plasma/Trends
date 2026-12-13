"""Exact R1D26 replay and independent 5/5/3 local triage batches."""
import argparse
import json
import time
import zipfile
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from execution.local_corpus_matrix import MATRIX,load_matrix,page_path
from verification.full_local_corpus import PLAN as CORPUS,FRESH_PLAN,eligible_papers,references,source_document,proposals
from verification.full_local_checkpoint import atomic,context
from verification.local_corpus_review import preflight
from verification.local_proposal_recovery import additions
from verification.local_recovery_screening import select_additions,union
from verification.local_candidate_triage import profiles,assess_profiles,select
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=CORPUS.parent.parent/"rev04e05z_r1d27_local/triage_plan.json"
PROFILE=CORPUS.parent.parent/"rev04e05z_r1d26_local/matrix_plan.json"


def read_prior(archive,expected_hash,expected_pages):
    require(digest(archive.read_bytes())==expected_hash,"Prior evidence archive drift")
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
        require(len(names)==len(set(names)),"Duplicate archive members")
        summary=json.loads(z.read("summary.json"))
        require(summary["complete"] and summary["processed_pages"]==316,"Prior matrix incomplete")
        rows={}
        for name in names:
            if name in ("context.json","matrix-context.json","summary.json"):
                continue
            raw=z.read(name)
            obj=json.loads(raw)
            r=obj["row"]
            k=(r["paper"],r["page"])
            require(k in expected_pages and k not in rows and name.endswith(f"/{k[0]}-{k[1]:04d}.json"),"Prior checkpoint roster drift")
            require(raw==canonical(obj) and obj["context_sha256"]==summary["context_sha256"] and obj["row_sha256"]==digest(canonical(r)),"Prior checkpoint integrity drift")
            rows[k]=r
        require(set(rows)==expected_pages,"Prior matrix page roster incomplete")
        require(digest(canonical([[*k,digest(canonical(v))] for k,v in sorted(rows.items())]))==summary["page_evidence_sha256"],"Prior page evidence digest drift")
    return rows


def inputs(archive,original):
    plan=json.loads(PLAN.read_text())
    corpus=json.loads(CORPUS.read_text())
    groups=load_matrix(corpus,json.loads(MATRIX.read_text()))
    papers=eligible_papers(corpus)
    expected={(r[0],n) for r in papers for n in range(1,r[4]+1)}
    refs=references(corpus)
    require(len(refs)==102 and sum(len(r["refs"]) for r in refs.values())==241,"Annotation denominator drift")
    prior=read_prior(archive,plan["prior_archive_sha256"],expected)
    old=read_prior(original,plan["original_archive_sha256"],expected)
    profile=json.loads(PROFILE.read_text())["selection"]
    controls=json.loads(FRESH_PLAN.read_text())["controls"]
    require(all(prior[k]["prior_row_sha256"]==digest(canonical(old[k])) for k in expected),"Prior revision link drift")
    require(sum(prior[k]["candidates"] for k in refs)==76728 and sum(prior[k]["matched"] for k in refs)==241,"Prior annotated scope drift")
    conf={"source":context(corpus,refs,controls),"profile":profile,"plan_sha256":digest(PLAN.read_bytes()),
          "runner_sha256":digest(Path(__file__).read_bytes()),"prior_archive_sha256":plan["prior_archive_sha256"],
          "original_archive_sha256":plan["original_archive_sha256"]}
    return plan,groups,refs,prior,old,controls,profile,conf


def setup(root,groups,conf):
    root.mkdir(parents=True,exist_ok=True)
    p=root/"context.json"
    if p.exists():
        require(p.read_bytes()==canonical(conf),"Triage checkpoint context changed")
    else:
        require(not list(root.iterdir()),"Unpinned checkpoint directory")
        atomic(p,conf)
    for g in groups:
        (root/g).mkdir(exist_ok=True)
    return digest(canonical(conf))


def assess(page,ref,prior,old,controls,profile,plan):
    base=proposals(page,controls)
    for stage,qs in base.items():
        require(digest(canonical(qs))==old["stages"][stage]["candidate_sha256"],"R1D22 candidate replay drift")
    qs,_=union(base["INTEGRATED"],select_additions(page,additions(page,controls,base),profile))
    require(digest(canonical(qs))==prior["candidate_sha256"] and len(qs)==prior["candidates"],"R1D26 candidate replay drift")
    require(ref["points"]==[page.width,page.height] and ref["rotation"]==0,"Reference frame drift")
    result=assess_profiles(page,qs,ref["refs"],plan)
    require(result["baseline_matched_ids"]==prior["matched_ids"] and result["baseline_covered"]==prior["covered"],"R1D26 matching replay drift")
    return {"paper":prior["paper"],"page":prior["page"],"pdf_sha256":prior["pdf_sha256"],
            "prior_row_sha256":digest(canonical(prior)),"candidate_sha256":prior["candidate_sha256"],
            "annotations":len(ref["refs"]),"replay":"EXACT",**result}


def read_checkpoint(path,k,ctx,prior,ref,cs):
    raw=path.read_bytes()
    obj=json.loads(raw)
    r=obj["row"]
    require(raw==canonical(obj) and obj["context_sha256"]==ctx and obj["row_sha256"]==digest(canonical(r)),"Checkpoint integrity drift")
    require((r["paper"],r["page"])==k and r["prior_row_sha256"]==digest(canonical(prior)) and r["candidate_sha256"]==prior["candidate_sha256"] and r["pdf_sha256"]==prior["pdf_sha256"] and r["replay"]=="EXACT","Checkpoint identity drift")
    ids={q["region_id"] for q in ref["refs"]}
    n=prior["candidates"]
    require(r["annotations"]==len(ids) and r["baseline_candidates"]==n and set(r["baseline_matched_ids"])==ids,"Checkpoint denominator drift")
    require(len(r["candidate_ids"])==len(set(r["candidate_ids"]))==n and sum(r["categories"].values())==n,"Checkpoint candidate inventory drift")
    require(len(r["trials"])==len(cs),"Trial roster drift")
    gate=int(r["math_gate_mask"],16)
    all_mask=(1<<n)-1
    require(0<=gate<=all_mask,"Gate mask drift")
    for c,t in zip(cs,r["trials"],strict=True):
        kept=int(t["kept_mask"],16)
        active=all_mask if c["gate"]=="all" else gate
        require(t["id"]==c["id"] and 0<=kept<=all_mask and kept&active==kept,"Trial mask drift")
        require(t["retained"]==kept.bit_count() and t["gated_out"]==n-active.bit_count() and t["suppressed"]==len(t["links"]) and t["retained"]+t["gated_out"]+t["suppressed"]==n,"Trial accounting drift")
        suppressed={i for i,j in t["links"]}
        require(len(suppressed)==len(t["links"]) and all(0<=i<n and 0<=j<n and active>>i&1 and not kept>>i&1 and kept>>j&1 for i,j in t["links"]),"Suppression representative drift")
        matched=set(t["matched_ids"])
        require(matched<=ids and t["matched"]==len(matched)<=t["covered"]<=len(ids) and t["lost"]==sorted(ids-matched),"Trial match accounting drift")
    return r


def collect(root,papers,refs,prior,ctx,cs):
    eligible={r[0] for r in papers}
    expected={k for k in refs if k[0] in eligible}
    allowed={page_path(root,k) for k in expected}
    require(all(p in allowed or p.suffix==".tmp" for p in root.iterdir()),"Unknown checkpoint file")
    return {k:read_checkpoint(page_path(root,k),k,ctx,prior[k],refs[k],cs) for k in expected if page_path(root,k).exists()}


def worker(args):
    root,pdf_root,archive,original,g,limit,seconds=args
    plan,groups,refs,prior,old,controls,profile,conf=inputs(archive,original)
    ctx=setup(root,groups,conf)
    papers=groups[g]
    preflight(pdf_root,{"papers":papers})
    done=collect(root/g,papers,refs,prior,ctx,profiles(plan))
    start=time.monotonic()
    added=0
    for ident,name,version,role,count,size,sha in papers:
        if added>=limit or time.monotonic()-start>=seconds:
            break
        wanted={k[1] for k in refs if k[0]==ident and k not in done}
        if not wanted:
            continue
        path=pdf_root/name
        for p in source_document(path,ident,count):
            k=(ident,p.page)
            if p.page not in wanted:
                continue
            if added>=limit or time.monotonic()-start>=seconds:
                break
            page=replace(p,paper=digest(canonical([ident,p.page,sha])))
            r=assess(page,refs[k],prior[k],old[k],controls,profile,plan)
            require(path.stat().st_size==size and digest(path.read_bytes())==sha,"PDF changed during evaluation")
            atomic(page_path(root/g,k),{"context_sha256":ctx,"row_sha256":digest(canonical(r)),"row":r})
            done[k]=r
            added+=1
            print(json.dumps({"group":g,"page":list(k),"processed":len(done),"new_pages":added}),flush=True)
    return len(done)


def merge(root,archive,original):
    plan,groups,refs,prior,old,controls,profile,conf=inputs(archive,original)
    ctx=setup(root,groups,conf)
    cs=profiles(plan)
    rows={}
    statuses={}
    for g,papers in groups.items():
        part=collect(root/g,papers,refs,prior,ctx,cs)
        require(not rows.keys()&part.keys(),"Duplicate group checkpoint")
        rows.update(part)
        statuses[g]={"processed":len(part),"expected":sum(k[0] in {r[0] for r in papers} for k in refs)}
    complete=set(rows)==set(refs)
    n=sum(r["annotations"] for r in rows.values())
    chosen,trials=select(cs,list(rows.values()),n)
    require(trials[0]["matched"]==n and trials[0]["retained"]==sum(r["baseline_candidates"] for r in rows.values()),"Neutral control drift")
    categories=Counter()
    for r in rows.values():
        categories.update(r["categories"])
    out={"revision":plan["revision"],"context_sha256":ctx,"complete":complete,"processed_pages":len(rows),"expected_pages":len(refs),"annotations":n,
         "baseline_candidates":trials[0]["retained"],"categories":dict(categories),"groups":statuses,
         "selected":chosen if complete else None,"partial_best":None if complete else chosen,
         "full_coverage_profiles":sum(t["matched"]==n and not t["lost"] for t in trials),"trials":trials,
         "page_evidence_sha256":digest(canonical([[*k,digest(canonical(r))] for k,r in sorted(rows.items())])),
         "scope":"EXPOSED_DRAFT_ANNOTATED_PAGES_ONLY","classification":"REVIEW_PRIORITY_ONLY","adoption":"BLOCKED",
         "reference_review":"NOT_EVALUATED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","default_changed":False}
    if complete and chosen:
        selected_id=chosen["config"]["id"]
        by_paper=defaultdict(Counter)
        zero=Counter()
        for k,r in rows.items():
            t=r["trials"][selected_id]
            counts={"pages":1,"annotations":r["annotations"],"baseline_candidates":r["baseline_candidates"],"retained":t["retained"],"matched":t["matched"]}
            by_paper[k[0]].update(counts)
            if not r["annotations"]:
                zero.update(counts)
        out["by_paper"]={k:dict(v) for k,v in by_paper.items()}
        out["zero_reference_pages"]=dict(zero)
    atomic(root/"summary.json",out)
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("prior_archive",type=Path)
    p.add_argument("original_archive",type=Path)
    p.add_argument("--checkpoint-dir",type=Path,required=True)
    p.add_argument("--group",choices=("A","B","C","all"),default="all")
    p.add_argument("--max-new-pages",type=int,default=10)
    p.add_argument("--max-seconds",type=int,default=35)
    p.add_argument("--workers",type=int,choices=(1,2,3),default=3)
    p.add_argument("--merge-only",action="store_true")
    a=p.parse_args()
    require(a.max_new_pages>0 and a.max_seconds>0,"Invalid batch limits")
    plan,groups,refs,prior,old,controls,profile,conf=inputs(a.prior_archive,a.original_archive)
    setup(a.checkpoint_dir,groups,conf)
    if not a.merge_only:
        chosen=list(groups) if a.group=="all" else [a.group]
        with ProcessPoolExecutor(max_workers=min(a.workers,len(chosen))) as pool:
            list(pool.map(worker,[(a.checkpoint_dir,a.pdf_root,a.prior_archive,a.original_archive,g,a.max_new_pages,a.max_seconds) for g in chosen]))
    r=merge(a.checkpoint_dir,a.prior_archive,a.original_archive)
    print(json.dumps({k:v for k,v in r.items() if k!="trials"},sort_keys=True))


if __name__=="__main__":
    main()
