"""Replay selected native candidates and build auditable structure hypotheses."""
import argparse
import json
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from execution.triage_matrix import inputs as prior_inputs
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers,source_document,proposals
from verification.local_proposal_recovery import additions
from verification.local_recovery_screening import select_additions,union
from verification.local_candidate_triage import features,rank,conflict_masks,retain
from verification.native_structure_graph import build_structure,validate_structure
from verification.doclaynet_bands.runner import evaluate
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d28_local/structure_plan.json"


def pilot(job):
    root,triage,recovery,original,ident,n=job
    plan=json.loads(PLAN.read_text())
    tp,groups,refs,prior,old,controls,profile,conf=prior_inputs(recovery,original)
    r=next(r for r in eligible_papers(json.loads(CORPUS.read_text())) if r[0]==ident)
    path=root/r[1]
    require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6],"PDF identity drift")
    p=next(x for x in source_document(path,ident,r[4]) if x.page==n)
    p=replace(p,paper=digest(canonical([ident,n,r[6]])))
    key=(ident,n)
    base=proposals(p,controls)
    for stage,qs in base.items():
        require(digest(canonical(qs))==old[key]["stages"][stage]["candidate_sha256"],"Original candidate drift")
    qs,_=union(base["INTEGRATED"],select_additions(p,additions(p,controls,base),profile))
    require(digest(canonical(qs))==prior[key]["candidate_sha256"],"Recovery candidate drift")
    with zipfile.ZipFile(triage) as z:
        sm=json.loads(z.read("summary.json"))
        require(sm["complete"] and sm["processed_pages"]==102 and sm["annotations"]==241,"Triage scope drift")
        cfg=sm["selected"]["config"]
        require(cfg=={"gate":"math_or_label","glyph_jaccard":.5,"id":27,"iou":.9,"ranking":"evidence"},"Triage profile drift")
        names=[x for x in z.namelist() if x.endswith(f"/{ident}-{n:04d}.json")]
        require(len(names)==1,"Triage checkpoint roster drift")
        raw=z.read(names[0])
        obj=json.loads(raw)
        row=obj["row"]
        require(raw==canonical(obj) and obj["context_sha256"]==sm["context_sha256"] and obj["row_sha256"]==digest(canonical(row)),"Triage checkpoint drift")
    require(row["prior_row_sha256"]==digest(canonical(prior[key])) and row["candidate_sha256"]==prior[key]["candidate_sha256"],"Triage source drift")
    require(row["candidate_ids"]==[q["candidate_id"] for q in qs],"Candidate identity drift")
    fs=features(p,qs)
    gate=sum(1<<i for i,f in enumerate(fs) if f.gate)
    mask=conflict_masks(qs,fs,[cfg["iou"]],[cfg["glyph_jaccard"]])[cfg["iou"],cfg["glyph_jaccard"]]
    kept,links=retain(rank(fs,cfg["ranking"]),gate,mask)
    trial=row["trials"][cfg["id"]]
    require(hex(kept)==trial["kept_mask"] and links==trial["links"],"Exact selected mask replay drift")
    selected=[q for i,q in enumerate(qs) if kept>>i&1]
    require(len(selected)==trial["retained"],"Selected count drift")
    glyphs={tuple(g.ref):g for l in p.lines for g in l.features}
    require(len(glyphs)==sum(len(l.features) for l in p.lines),"Duplicate page glyph")
    records=[]
    counts=Counter()
    for q in selected:
        graph=build_structure(q,glyphs,plan["geometry"])
        validate_structure(graph,q,glyphs,plan["geometry"])
        records.append(graph)
        counts.update(candidates=1,source_glyph_occurrences=graph["source_glyph_count"],baseline_runs=len(graph["runs"]))
        counts[graph["structure_status"]]+=1
        for h in graph["hypotheses"]:
            counts[h["kind"]]+=1
            counts[h["status"]]+=1
    # Reference evaluation happens after native graph construction.
    ev,_=evaluate(refs[key]["refs"],selected)
    require(sorted(ev["matched_ids"])==trial["matched_ids"] and ev["matched"]==trial["matched"],"Draft matching replay drift")
    require(digest(path.read_bytes())==r[6],"Source changed during analysis")
    return {"paper":ident,"page":n,"pdf_sha256":r[6],"candidate_replay":"EXACT","triage_replay":"EXACT",
            "annotations":len(refs[key]["refs"]),"matched":ev["matched"],"counts":dict(counts),"graphs":records}


def run(root,triage,recovery,original,workers=3):
    plan=json.loads(PLAN.read_text())
    for p,k in ((triage,"triage_archive_sha256"),(recovery,"recovery_archive_sha256"),(original,"original_archive_sha256")):
        require(digest(p.read_bytes())==plan[k],"Pinned archive drift")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        pages=list(pool.map(pilot,[(root,triage,recovery,original,i,n) for i,n in plan["pilot_pages"]]))
    total=Counter()
    for p in pages:
        total.update(p["counts"])
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"pages":pages,
            "totals":dict(total),"annotations":sum(p["annotations"] for p in pages),"matched":sum(p["matched"] for p in pages),
            "scope":"EXPOSED_THREE_PAGE_STRUCTURE_PILOT","source_fidelity":"EXACT_REPLAY_AND_PARTITION",
            "structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED",
            "reference_review":"NOT_EVALUATED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "raw_pdf_export":False,"source_text_export":False,"default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("pdf_root","triage","recovery","original"):
        p.add_argument(name,type=Path)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--workers",type=int,choices=(1,2,3),default=3)
    a=p.parse_args()
    r=run(a.pdf_root,a.triage,a.recovery,a.original,a.workers)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({**r,"pages":[{k:v for k,v in p.items() if k!="graphs"} for p in r["pages"]]},sort_keys=True))

if __name__=="__main__":
    main()
