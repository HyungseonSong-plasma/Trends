"""Fixed source-only additive proposal recovery on exposed failure pages."""
import argparse
import json
import zipfile
from pathlib import Path
from dataclasses import replace
from statistics import median
from concurrent.futures import ProcessPoolExecutor
from verification.full_local_corpus import PLAN as CORPUS,FRESH_PLAN,eligible_papers,references,source_document,assess_page,proposals
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from verification.doclaynet_additive.runner import replay_features
from verification.recall_screening.screen import passes
from verification.recall_first.generation import Pool,windows
from verification.doclaynet_bands.runner import merge_bands,evaluate
from verification.reference_review import normalize
from verification.reference_localization import iou
from document.native_geometry import bounding_union

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d24_local/recovery_plan.json"
CHANNELS=("STRICT_WORD_RESCUE","HALF_COLUMN","GLYPH_SUFFIX")
RESCUE=dict(max_lines=4,seed="strict_or_label",mean_words=3,blocked="not_all_blocked",gutter="all",labels="at_most_one",id=0)


def seeded(l):
    return l.strict or l.extended or l.label is not None


def half_column(page):
    pool=Pool(page)
    groups=[[i for i,l in enumerate(page.lines) if l.bbox[2]<=page.width/2],
            [i for i,l in enumerate(page.lines) if l.bbox[0]>=page.width/2]]
    if min(map(len,groups))<2:
        return pool
    for ids in groups:
        seq=sorted(ids,key=lambda i:((page.lines[i].bbox[1]+page.lines[i].bbox[3])/2,page.lines[i].bbox[0],i))
        for group in windows(seq,24):
            if any(seeded(page.lines[i]) for i in group):
                pool.add_lines(group,"half_column")
        for bandgroup in windows(merge_bands(page,seq,0),3):
            group=[i for band in bandgroup for i in band]
            if any(seeded(page.lines[i]) for i in group):
                pool.add_lines(group,"half_column")
    return pool


def glyph_suffix(page):
    pool=Pool(page)
    for i,line in enumerate(page.lines):
        if not seeded(line):
            continue
        gs=sorted((g for g in line.features if g.role!="space"),key=lambda g:(g.bbox[0],g.ref))
        if len(gs)<4:
            continue
        h=median(g.bbox[3]-g.bbox[1] for g in gs)
        if h<=0:
            continue
        for n in range(4,min(32,len(gs))+1):
            members=gs[-n:]
            refs={g.ref for g in members}
            box=bounding_union([g.bbox for g in members])
            pool.add(refs,"glyph_suffix")
            x0,y0,x1,y1=box
            neighbors=[l for j,l in enumerate(page.lines) if j!=i and l.bbox[0]>=x0-.5*h and l.bbox[2]<=x1+.5*h
                and l.bbox[3]-l.bbox[1]<=1.5*h and l.bbox[2]-l.bbox[0]<=1.5*(x1-x0)
                and (l.bbox[1]+l.bbox[3])/2>=(y0+y1)/2 and max(0,l.bbox[1]-y1,y0-l.bbox[3])<=.5*h]
            if neighbors:
                pool.add(refs|{g for l in neighbors for g in l.glyphs},"glyph_suffix")
    return pool


def token(q):
    return canonical([q["bbox_1000"],sorted(q["glyph_refs"])])


def convert(page,pool,channel):
    out=[]
    for refs,box in sorted(pool.items):
        normal=normalize(box,page.width,page.height)
        out.append({"candidate_id":digest(canonical([channel,page.paper,normal,refs])),
                    "bbox_1000":normal,"glyph_refs":refs,
                    "line_refs":[page.lines[j].ref for j in pool.items[(refs,box)]["lines"]],"channel":channel})
    return out


def additions(page,controls,base):
    fs,_=replay_features(page,base["D3"],controls["D4"])
    channels={"STRICT_WORD_RESCUE":[{**q,"channel":CHANNELS[0]} for q,f in zip(base["D3"],fs,strict=True)
                  if all(passes(f,k,v) for k,v in RESCUE.items() if k!="id")],
              "HALF_COLUMN":convert(page,half_column(page),CHANNELS[1]),
              "GLYPH_SUFFIX":convert(page,glyph_suffix(page),CHANNELS[2])}
    existing={token(q) for q in base["INTEGRATED"]}
    out={}
    for channel,qs in channels.items():
        seen=set(existing)
        out[channel]=[]
        for q in qs:
            t=token(q)
            if t not in seen:
                out[channel].append(q)
                seen.add(t)
    return out


def assess(refs,base,channels):
    before,_=evaluate(refs,base)
    seen={token(q) for q in base}
    union=list(base)
    counts={}
    results={}
    for channel,qs in channels.items():
        solo,_=evaluate(refs,base+qs)
        results[channel]={"added":len(qs),"matched":solo["matched"],
                          "recovered":sorted(solo["matched_ids"]-before["matched_ids"]),
                          "lost":sorted(before["matched_ids"]-solo["matched_ids"])}
        counts[channel]=0
        for q in qs:
            t=token(q)
            if t not in seen:
                union.append(q)
                seen.add(t)
                counts[channel]+=1
    require(len({q["candidate_id"] for q in union})==len(union),"Duplicate candidate ID")
    after,owners=evaluate(refs,union)
    assigned={i:j for j,i in owners.items()}
    return {"before":{**before,"matched_ids":sorted(before["matched_ids"])},
            "after":{**after,"matched_ids":sorted(after["matched_ids"])},
            "channel_trials":results,"unique_additions":counts,
            "recovered":sorted(after["matched_ids"]-before["matched_ids"]),
            "lost":sorted(before["matched_ids"]-after["matched_ids"]),
            "regions":[{"region_id":r["region_id"],
                        "best_iou":max((iou(r["bbox_1000"],q["bbox_1000"]) for q in union),default=0),
                        "matched_channel":union[assigned[i]].get("channel") if i in assigned else None}
                       for i,r in enumerate(refs)]}


def target(job):
    root,archive,ident,n=job
    plan=json.loads(CORPUS.read_text())
    refs=references(plan)
    controls=json.loads(FRESH_PLAN.read_text())["controls"]
    r=next(r for r in eligible_papers(plan) if r[0]==ident)
    path=root/r[1]
    require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6],"PDF drift")
    p=next(x for x in source_document(path,ident,r[4]) if x.page==n)
    p=replace(p,paper=digest(canonical([ident,n,r[6]])))
    with zipfile.ZipFile(archive) as z:
        names=[k for k in z.namelist() if k.endswith(f"/{ident}-{n:04d}.json")]
        require(len(names)==1,"Checkpoint roster drift")
        saved=json.loads(z.read(names[0]))
        old=saved["row"]
        require(digest(canonical(old))==saved["row_sha256"] and old["paper"]==ident and old["page"]==n and old["pdf_sha256"]==r[6],"Checkpoint drift")
    ref=refs[ident,n]
    actual=assess_page(p,controls,ref)
    require(canonical(actual)==canonical({k:old[k] for k in actual}),"Baseline replay mismatch")
    base=proposals(p,controls)
    out=assess(ref["refs"],base["INTEGRATED"],additions(p,controls,base))
    return {"paper":ident,"page":n,**out}


def run(root,archive,workers=3):
    plan=json.loads(PLAN.read_text())
    require(plan["channels"]["STRICT_WORD_RESCUE"]==RESCUE,"Rescue control drift")
    require(digest(archive.read_bytes())=="f0e56d812e1081edb15d9734762536c4f263a85c2a586d681664c9a6853672ee","Archive drift")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        result=list(pool.map(target,[(root,archive,i,n) for i,n in plan["targets"]]))
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"pages":result,
            "scope":"EXPOSED_FAILURE_PAGES_ONLY","adoption":"BLOCKED","reference_review":"NOT_EVALUATED",
            "generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("evidence",type=Path)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--workers",type=int,choices=(1,2,3),default=3)
    a=p.parse_args()
    r=run(a.pdf_root,a.evidence,a.workers)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({**r,"pages":[{k:v for k,v in p.items() if k!="regions"} for p in r["pages"]]},sort_keys=True))


if __name__=="__main__":
    main()
