"""Reproduce and attribute local matrix misses without source text export or acquisition."""
import argparse
import json
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from verification.full_local_corpus import PLAN as CORPUS,FRESH_PLAN,eligible_papers,references,source_document,assess_page,proposals
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from verification.doclaynet_additive.runner import replay_features
from verification.doclaynet_screening_audit.runner import failed_predicates,signature,geometry_detail
from verification.doclaynet_bands.runner import new_candidates
from verification.reference_localization import iou
from verification.reference_review import normalize

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d23_local/audit_plan.json"


def classify(generated,integrated):
    require(0<=integrated<=generated,"Integrated threshold count exceeds generated")
    return "GENERATION_GEOMETRY_MISS" if not generated else "SCREENING_LOSS" if not integrated else "MATCHING_COMPETITION"


def line_inventory(page,ref):
    x0,y0,x1,y1=ref["bbox_1000"]
    out=[]
    for l in page.lines:
        boxes=[normalize(g.bbox,page.width,page.height) for g in l.features]
        inside=sum(x0<=(b[0]+b[2])/2<=x1 and y0<=(b[1]+b[3])/2<=y1 for b in boxes)
        if inside:
            out.append({"ref":l.ref,"box":normalize(l.bbox,page.width,page.height),
                        "glyphs":len(l.features),"inside":inside,"roles":dict(Counter(g.role for g in l.features)),
                        "words":l.words,"strict":l.strict,"extended":l.extended,"blocked":l.blocked,"label_present":l.label is not None})
    return out


def target(job):
    pdf_root,archive,ident,n=job
    plan=json.loads(CORPUS.read_text())
    refs=references(plan)
    controls=json.loads(FRESH_PLAN.read_text())["controls"]
    r=next(r for r in eligible_papers(plan) if r[0]==ident)
    path=pdf_root/r[1]
    require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6],"Source identity drift")
    page=next(p for p in source_document(path,ident,r[4]) if p.page==n)
    page=replace(page,paper=digest(canonical([ident,n,r[6]])))
    with zipfile.ZipFile(archive) as z:
        members=[k for k in z.namelist() if k.endswith(f"/{ident}-{n:04d}.json")]
        require(len(members)==1,"Checkpoint identity mismatch")
        saved=json.loads(z.read(members[0]))
    old=saved["row"]
    require(digest(canonical(old))==saved["row_sha256"] and old["paper"]==ident and old["page"]==n and old["pdf_sha256"]==r[6],"Checkpoint source drift")
    ref=refs[ident,n]
    actual=assess_page(page,controls,ref)
    require(canonical(actual)==canonical({k:old[k] for k in actual}),"Exact candidate/stage replay mismatch")
    qs=proposals(page,controls)
    fs,failures=replay_features(page,qs["D3"],controls["D4"])
    bands=new_candidates(page,controls["band"],{canonical([q["bbox_1000"],sorted(q["glyph_refs"])]) for q in qs["D3"]})
    union=qs["D3"]+bands
    out=[]
    for a in ref["refs"]:
        if a["region_id"] not in old["stages"]["INTEGRATED"]["unmatched_ids"]:
            continue
        hits=[i for i,q in enumerate(qs["D3"]) if iou(a["bbox_1000"],q["bbox_1000"])>=.5]
        nh=sum(iou(a["bbox_1000"],q["bbox_1000"])>=.5 for q in union)
        fh=sum(iou(a["bbox_1000"],q["bbox_1000"])>=.5 for q in qs["INTEGRATED"])
        out.append({"region_id":a["region_id"],"bbox":a["bbox_1000"],"cause":classify(nh,fh),
                    "threshold_counts":{"D3":len(hits),"GENERATION_UNION":nh,"INTEGRATED":fh},
                    "D4_rejections":dict(Counter(signature(failures[i]) for i in hits)),
                    "alternative_rejections":dict(Counter(signature(failed_predicates(fs[i],controls["additive"])) for i in hits)),
                    "geometry":geometry_detail(page,a,union),"native_lines_intersecting":line_inventory(page,a)})
    require(len(out)==len(old["stages"]["INTEGRATED"]["unmatched_ids"]),"Incomplete region audit")
    return {"paper":ident,"page":n,"replay":"EXACT","regions":out}


def run(pdf_root,archive,workers=3):
    plan=json.loads(PLAN.read_text())
    require(digest(archive.read_bytes())==plan["evidence_sha256"],"Matrix evidence archive digest mismatch")
    jobs=[(pdf_root,archive,i,n) for i,n in plan["targets"]]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        pages=list(pool.map(target,jobs))
    causes=Counter(r["cause"] for p in pages for r in p["regions"])
    require(sum(causes.values())==plan["expected_misses"],"Failure roster count drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"pages":pages,
            "failure_partition":dict(causes),"scope":"EXPOSED_DEVELOPMENT_ONLY","reference_review":"NOT_EVALUATED",
            "adoption":"BLOCKED","holdout_access":False,"external_acquisition":False,"default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("evidence",type=Path)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--workers",type=int,choices=(1,2,3),default=3)
    a=p.parse_args()
    result=run(a.pdf_root,a.evidence,a.workers)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))


if __name__=="__main__":
    main()
