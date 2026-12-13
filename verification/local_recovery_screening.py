"""Screen only new recovery hypotheses; preserve the original integrated pool."""
import argparse
import json
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from itertools import product
from pathlib import Path

from verification.full_local_corpus import PLAN as CORPUS,FRESH_PLAN,eligible_papers,references,source_document,proposals
from verification.local_proposal_recovery import additions,token,CHANNELS
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from verification.recall_screening.screen import edges,matching

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d25_local/screening_plan.json"


def configs(plan):
    space=plan["space"]
    keys=tuple(space)
    return [dict(id=i,**dict(zip(keys,values,strict=True))) for i,values in enumerate(product(*(space[k] for k in keys)))]


def source_features(page,channels):
    lines={tuple(l.ref):l for l in page.lines}
    glyphs={tuple(g.ref):g for l in page.lines for g in l.features}
    out={}
    for name in CHANNELS:
        out[name]=[]
        for q in channels[name]:
            ls=[lines[tuple(r)] for r in q["line_refs"]]
            gs=[glyphs[tuple(r)] for r in q["glyph_refs"]]
            require(bool(ls) and bool(gs),"Missing native membership")
            roles={g.role for g in gs}
            out[name].append((len(ls),sum(l.words for l in ls),sum(g.role!="space" for g in gs),roles))
    return out


def passes_recovery(name,f,c):
    n,words,ng,roles=f
    if name=="STRICT_WORD_RESCUE":
        return c["strict_word_rescue"]
    if name=="HALF_COLUMN":
        limit=c["column_max_lines"]
        mean=c["column_max_mean_words"]
        return (limit is None or n<=limit) and (mean is None or words<=mean*n)
    if name=="GLYPH_SUFFIX":
        seed=c["suffix_seed"]
        limit=c["suffix_max_glyphs"]
        return (limit is None or ng<=limit) and (seed=="any" or "relation" in roles or (seed=="operator_or_relation" and "operator" in roles))
    raise ValueError("Unknown recovery channel")


def select_additions(page,channels,c):
    fs=source_features(page,channels)
    return {name:[q for q,f in zip(channels[name],fs[name],strict=True) if passes_recovery(name,f,c)] for name in CHANNELS}


def union(base,channels):
    seen={token(q) for q in base}
    require(len(seen)==len(base),"Duplicate baseline proposal")
    result=list(base)
    counts=Counter()
    for name in CHANNELS:
        for q in channels[name]:
            t=token(q)
            if t not in seen:
                seen.add(t)
                result.append(q)
                counts[name]+=1
    require(len({q["candidate_id"] for q in result})==len(result),"Duplicate candidate ID")
    return result,dict(counts)


def trial_page(page,refs,base,channels,profiles):
    # A shared index and source-only bitmasks avoid recomputing IoU for each trial.
    all_q,_=union(base,channels)
    index={token(q):i for i,q in enumerate(all_q)}
    es=edges([{"bbox":r["bbox_1000"]} for r in refs],[q["bbox_1000"] for q in all_q])
    base_mask=(1<<len(base))-1
    def measure(mask):
        covered,owners=matching(es,mask)
        ids={refs[i]["region_id"] for i in owners.values()}
        return covered,ids
    _,prior=measure(base_mask)
    fs=source_features(page,channels)
    cache={}
    trials=[]
    for c in profiles:
        mask=base_mask
        for name in CHANNELS:
            fields={"STRICT_WORD_RESCUE":("strict_word_rescue",),"HALF_COLUMN":("column_max_lines","column_max_mean_words"),"GLYPH_SUFFIX":("suffix_seed","suffix_max_glyphs")}[name]
            key=(name,*(c[k] for k in fields))
            if key not in cache:
                m=0
                for q,f in zip(channels[name],fs[name],strict=True):
                    if passes_recovery(name,f,c):
                        m|=1<<index[token(q)]
                cache[key]=m
            mask|=cache[key]
        covered,ids=measure(mask)
        trials.append({"id":c["id"],"candidates":mask.bit_count(),"added":mask.bit_count()-len(base),
                       "covered":covered,"matched":len(ids),"lost":sorted(prior-ids),"matched_ids":sorted(ids)})
    return trials


def target(job):
    root,archive,ident,n,profiles=job
    plan=json.loads(CORPUS.read_text())
    refs=references(plan)[ident,n]
    controls=json.loads(FRESH_PLAN.read_text())["controls"]
    r=next(r for r in eligible_papers(plan) if r[0]==ident)
    path=root/r[1]
    require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6],"PDF identity drift")
    p=next(x for x in source_document(path,ident,r[4]) if x.page==n)
    p=replace(p,paper=digest(canonical([ident,n,r[6]])))
    require(refs["points"]==[p.width,p.height] and refs["rotation"]==0,"Reference frame drift")
    with zipfile.ZipFile(archive) as z:
        names=[k for k in z.namelist() if k.endswith(f"/{ident}-{n:04d}.json")]
        require(len(names)==1,"Checkpoint roster drift")
        saved=json.loads(z.read(names[0]))
    old=saved["row"]
    require(digest(canonical(old))==saved["row_sha256"] and old["paper"]==ident and old["page"]==n and old["pdf_sha256"]==r[6],"Checkpoint drift")
    base=proposals(p,controls)
    for stage,qs in base.items():
        require(digest(canonical(qs))==old["stages"][stage]["candidate_sha256"],"Baseline candidate replay mismatch")
    channels=additions(p,controls,base)
    trials=trial_page(p,refs["refs"],base["INTEGRATED"],channels,profiles)
    return {"paper":ident,"page":n,"annotations":len(refs["refs"]),"base_candidates":len(base["INTEGRATED"]),
            "base_matched":old["stages"]["INTEGRATED"]["matched"],"trials":trials}


def choose(profiles,pages):
    target=sum(p["annotations"] for p in pages)
    out=[]
    for c in profiles:
        rows=[p["trials"][c["id"]] for p in pages]
        require(all(r["id"]==c["id"] for r in rows),"Trial order drift")
        out.append({"config":c,"candidates":sum(r["candidates"] for r in rows),"added":sum(r["added"] for r in rows),
                    "matched":sum(r["matched"] for r in rows),"covered":sum(r["covered"] for r in rows),
                    "lost":sorted(i for r in rows for i in r["lost"])})
    valid=[r for r in out if r["matched"]==target and r["covered"]==target and not r["lost"]]
    return min(valid,key=lambda r:(r["added"],r["config"]["id"]),default=None),out


def run(root,archive,prior,workers=3):
    plan=json.loads(PLAN.read_text())
    require(digest(archive.read_bytes())==plan["baseline_evidence_sha256"],"Archive drift")
    require(digest(prior.read_bytes())==plan["recovery_report_sha256"],"Recovery report drift")
    previous=json.loads(prior.read_text())
    profiles=configs(plan)
    require(len(profiles)==840,"Profile count drift")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        pages=list(pool.map(target,[(root,archive,i,n,profiles) for i,n in plan["targets"]]))
    selected,trials=choose(profiles,pages)
    require(sum(p["annotations"] for p in pages)==22 and sum(p["base_matched"] for p in pages)==14,"Reference scope drift")
    neutral=next(c for c in profiles if c["column_max_lines"] is None and c["column_max_mean_words"] is None and c["suffix_seed"]=="any" and c["suffix_max_glyphs"] is None and c["strict_word_rescue"])
    for p,old in zip(pages,previous["pages"],strict=True):
        t=p["trials"][neutral["id"]]
        require((p["paper"],p["page"])==(old["paper"],old["page"]) and t["candidates"]==old["after"]["candidates"] and t["matched_ids"]==old["after"]["matched_ids"],"R1D24 neutral replay mismatch")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"selected":selected,
            "trial_count":len(trials),"full_recovery_profiles":sum(t["matched"]==22 and not t["lost"] for t in trials),
            "neutral":trials[neutral["id"]],"trials":trials,"pages":pages,"scope":"EXPOSED_FAILURE_PAGES_ONLY",
            "full_corpus_revalidation":"NOT_EVALUATED","adoption":"BLOCKED","reference_review":"NOT_EVALUATED",
            "generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("evidence",type=Path)
    p.add_argument("recovery_report",type=Path)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--workers",type=int,choices=(1,2,3),default=3)
    a=p.parse_args()
    r=run(a.pdf_root,a.evidence,a.recovery_report,a.workers)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ("pages","trials")},sort_keys=True))


if __name__=="__main__":
    main()
