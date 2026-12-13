"""Compare immutable source annotations and frozen candidates without tuning."""
import argparse
import json
import math
import zipfile
from collections import Counter
from pathlib import Path

from verification.doclaynet_audit.runner import require
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_review_packet.runner import normalized_box
from verification.reference_localization import iou,valid_box
from verification.recall_screening.screen import matching

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d16/localization_plan.json"
THRESHOLD=.5


def load_archive(path,spec):
    require(digest(path.read_bytes())==spec["sha256"],"Archive digest mismatch")
    with zipfile.ZipFile(path) as z:
        name=spec["member"]
        require(z.namelist().count(name)==1,"Missing or duplicate archive member")
        require(z.getinfo(name).file_size<1_500_000_000,"Archive member exceeds size bound")
        with z.open(name) as f:
            obj=json.load(f)
    require(obj["revision"]==spec["revision"],"Artifact revision mismatch")
    if "canonical_sha256" in spec:
        require(digest(canonical(obj))==spec["canonical_sha256"],"Packet canonical digest mismatch")
    return obj


def validate_page(source,candidate):
    require(source["page_id"]==candidate["page_id"],"Page identity mismatch")
    require(source["source"]["pdf_sha256"]==candidate["pdf_sha256"],"PDF digest mismatch")
    points=source["pdf_points"]
    other=candidate["points"]
    require(len(points)==len(other)==2 and all(math.isfinite(v) and v>0 for v in points+other),"Invalid PDF dimensions")
    require(max(abs(a-b) for a,b in zip(points,other))<1e-6,"PDF coordinate frame mismatch")
    require(source["rotation"]==0 and max(map(abs,source["crop_origin"]))<1e-6,"Unsupported source frame")
    require(source["annotation_role"] in ("positive","negative"),"Unknown source role")
    refs=source["formula_regions"]
    require(bool(refs)==(source["annotation_role"]=="positive"),"Annotation role mismatch")
    for r in refs:
        require(r["geometry"]=="NOT_EVALUATED","Unexpected reference approval")
        require(normalized_box(r["source_xywh"],source["source_canvas"])==r["bbox_1000"],"Source geometry drift")
    qs=candidate["candidates"]
    require(candidate["D3"]==len(qs),"D3 count mismatch")
    for i,q in enumerate(qs):
        require(valid_box(q["bbox_1000"]),"Invalid candidate geometry")
        require(q["stages"] in (["D3"],["D3","D4"]),"Invalid stage membership")
        require(bool(q["line_refs"]) and bool(q["glyph_refs"]),"Missing native provenance")
        ident=digest(canonical([candidate["page_id"],i,q["bbox_1000"],q["line_refs"]]))
        require(q["candidate_id"]==ident,"Candidate identity mismatch")
    require(candidate["D4"]==sum("D4" in q["stages"] for q in qs),"D4 count mismatch")
    return refs,qs


def diagnose(refs,qs):
    # Every stage uses the same candidate indices; D4 can only remove candidates.
    stages={"D3":list(range(len(qs))),"D4":[i for i,q in enumerate(qs) if "D4" in q["stages"]]}
    scores=[[iou(r["bbox_1000"],q["bbox_1000"]) for q in qs] for r in refs]
    edges=tuple(tuple(j for j in sorted(range(len(qs)),key=lambda j:(-row[j],j)) if row[j]>=THRESHOLD) for row in scores)
    out={}
    traces=[{"region_id":r["region_id"],"reference_bbox_1000":r["bbox_1000"]} for r in refs]
    for stage,indices in stages.items():
        mask=sum(1<<j for j in indices)
        covered,owners=matching(edges,mask)
        assigned={i:j for j,i in owners.items()}
        out[stage]={"candidates":len(indices),"covered":covered,"matched":len(owners)}
        for i,row in enumerate(scores):
            best=max(indices,key=lambda j:(row[j],-j),default=None)
            matched=assigned.get(i)
            traces[i][stage]={"best_iou":row[best] if best is not None else 0.0,
                              "best_candidate_id":qs[best]["candidate_id"] if best is not None else None,
                              "matched_candidate_id":qs[matched]["candidate_id"] if matched is not None else None,
                              "matched_iou":row[matched] if matched is not None else None}
        require(covered==sum(t[stage]["best_iou"]>=THRESHOLD for t in traces),"Coverage accounting mismatch")
    require(out["D4"]["matched"]<=out["D3"]["matched"],"Subset matching invariant failed")
    causes=Counter()
    for t in traces:
        d3=t["D3"]["best_iou"]
        d4=t["D4"]["best_iou"]
        require(d4<=d3,"Subset coverage invariant failed")
        cause=("D3_BELOW_THRESHOLD" if d3<THRESHOLD else
               "D4_REMOVED_ALL_THRESHOLD_CANDIDATES" if d4<THRESHOLD else "D4_COVERED")
        t["diagnostic"]=cause
        causes[cause]+=1
    require(sum(causes.values())==len(refs),"Annotation partition mismatch")
    return {"annotations":len(refs),"stages":out,"diagnostics":dict(causes),"regions":traces}


def run(candidate_archive,source_archive):
    plan=json.loads(PLAN.read_text())
    c=load_archive(candidate_archive,plan["artifacts"]["candidate"])
    s=load_archive(source_archive,plan["artifacts"]["source"])
    expected=plan["expected"]
    require(c["scope"]=="SOURCE_ONLY_DEVELOPMENT_PREPARATION" and s["scope"]=="SOURCE_ONLY_DEVELOPMENT_REVIEW","Unexpected artifact scope")
    require(c["detector_evaluation"]==s["detector_evaluation"]=="NOT_EVALUATED","Unexpected evaluation status")
    require(s["adoption"]=="BLOCKED" and c["geometry_reference"]==s["geometry_reference"]=="BLOCKED","Unexpected reference approval")
    require(c["reference_manifest_sha256"]==s["reference_manifest_sha256"]==plan["manifest_sha256"],"Manifest link mismatch")
    require(c["source_pins"]==s["source_pins"],"Source pins mismatch")
    frozen=json.loads((PLAN.parents[1]/"rev04e05z_r1d14/detector_plan.json").read_text())
    require(c["config"]==frozen["controls"]["D4"],"Frozen D4 config mismatch")
    sp={p["page_id"]:p for p in s["pages"]}
    cp={p["page_id"]:p for p in c["pages"]}
    require(len(sp)==len(s["pages"])==len(cp)==len(c["pages"])==expected["pages"],"Page count or identity mismatch")
    require(set(sp)==set(cp),"Page roster mismatch")
    roles=Counter(p["annotation_role"] for p in sp.values())
    require(roles=={"positive":expected["positive"],"negative":expected["negative"]},"Role count mismatch")
    totals={stage:Counter() for stage in ("D3","D4")}
    by_role={role:{stage:Counter() for stage in totals} for role in roles}
    causes=Counter()
    seen_refs=set()
    seen_candidates=set()
    report=[]
    for pid,p in sp.items():
        refs,qs=validate_page(p,cp[pid])
        for r in refs:
            require(r["region_id"] not in seen_refs,"Duplicate source region ID")
            seen_refs.add(r["region_id"])
        for q in qs:
            require(q["candidate_id"] not in seen_candidates,"Duplicate candidate ID")
            seen_candidates.add(q["candidate_id"])
        d=diagnose(refs,qs)
        report.append({"page_id":pid,"annotation_role":p["annotation_role"],**d})
        causes.update(d["diagnostics"])
        for stage,counts in d["stages"].items():
            counts={**counts,"annotations":len(refs),"pages":1}
            totals[stage].update(counts)
            by_role[p["annotation_role"]][stage].update(counts)
    require(len(seen_refs)==expected["regions"],"Annotation count mismatch")
    for stage,t in totals.items():
        require(t["candidates"]==expected[stage]==c[stage+"_candidates"],"Candidate aggregate mismatch")
        require(t["annotations"]==expected["regions"] and t["pages"]==expected["pages"],"Stage scope mismatch")
    require(sum(causes.values())==expected["regions"],"Aggregate diagnostic partition mismatch")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),
            "artifact_pins":plan["artifacts"],"reference_manifest_sha256":plan["manifest_sha256"],
            "scope":"EXPOSED_DEVELOPMENT_DRAFT_DIAGNOSTIC","iou_threshold":THRESHOLD,
            "totals":{k:dict(v) for k,v in totals.items()},
            "by_annotation_role":{role:{k:dict(v) for k,v in values.items()} for role,values in by_role.items()},
            "diagnostics":dict(causes),"pages":report,
            "geometry_reference":"BLOCKED","semantic_reference":"BLOCKED","adoption":"BLOCKED",
            "independent_review":"PENDING","rights":"PENDING","detector_evaluation":"NOT_EVALUATED",
            "final_holdout":"NOT_EVALUATED","default_changed":False,"rule_tuning":False,
            "limitations":["Source annotations are not adjudicated gold.",
                           "Unassigned hypotheses are not false positives; annotated-negative pages may contain unlabelled formulas.",
                           "Coverage and matching are geometry diagnostics, not accepted recall or semantic accuracy.",
                           "Single-page PDF execution lacks document-level context."]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("candidate_archive",type=Path)
    p.add_argument("source_archive",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    r=run(a.candidate_archive,a.source_archive)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!="pages"},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
