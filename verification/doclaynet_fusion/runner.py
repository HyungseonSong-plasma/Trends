"""Build a provenance-aware region evidence ledger without promoting gold."""
import argparse
import hashlib
import json
import unicodedata
from collections import Counter
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN,center,contained,iou
from verification.doclaynet_characters.runner import native_lines,summarize
from verification.doclaynet_context.runner import map_box,accumulate
from verification.doclaynet_order.runner import CLASSES,candidate_summary
from verification.doclaynet_sequence.runner import recover
from verification.doclaynet_bag.runner import inventory,source_bags,bag_of,bag_summary,inspect as previous_inspect

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d10/fusion_plan.json"


def deficit(source,page):
    missing=source-page
    absent=Counter()
    insufficient=Counter()
    for char,n in missing.items():
        target=absent if page[char]==0 else insufficient
        target[unicodedata.category(char)]+=n
    return {"page_deficit":sum(missing.values()),"absent_categories":dict(absent),
            "insufficient_multiplicity_categories":dict(insufficient)}


def sequence_evidence(row,index,matches,points):
    canvas=(row["metadata"]["coco_width"],row["metadata"]["coco_height"])
    group=row["pdf_cells"][index]
    region=map_box(row["bboxes"][index],canvas,points)
    out=Counter(cells=len(group))
    for i,cell in enumerate(group):
        state,native=matches[(index,i)]
        out["state_"+state]+=1
        if state!="MATCHED":
            continue
        out["matched"]+=1
        if region is not None:
            out["contained"]+=int(contained(region,center(native)))
        source=map_box(cell["bbox"],canvas,points)
        if source is not None:
            score=iou(source,native)
            out["valid_geometry"]+=1
            out["iou_sum"]+=score
            out["iou_ge_05"]+=int(score>=.5)
    require(sum(v for k,v in out.items() if k.startswith("state_"))==len(group),"Cell state accounting mismatch")
    return dict(out)


def review_flags(record):
    flags=[]
    if record["category"]==3:
        flags.append("FORMULA_REFERENCE_REVIEW")
    if record["source_bounds"]!="VALID":
        flags.append("SOURCE_BOUNDS_EXCEPTION")
    if record["pdf_cohort"]=="BLOCKED":
        flags.append("PDF_UNAVAILABLE_FOR_DIAGNOSTIC")
    if record["pdf_cohort"]=="CROP_DIAGNOSTIC":
        flags.append("CROP_TRANSFORM_NOT_ADOPTED")
    d=record.get("deficit")
    if d and d["page_deficit"]:
        flags.append("PAGE_CODEPOINT_DEFICIT")
    s=record.get("sequence")
    if s is not None and s.get("matched",0)<s["cells"]:
        flags.append("PARTIAL_TEXT_CORRESPONDENCE")
    if s and s.get("contained",0)<s.get("matched",0):
        flags.append("SEQUENCE_CONTAINMENT_DISAGREEMENT")
    return flags


def make_ledger(row,prior,raw=None,points=None):
    groups=row["pdf_cells"]
    require(len(groups)==len(row["bboxes"])==len(row["category_id"]),"Region array mismatch")
    cohort="CROP_DIAGNOSTIC" if prior["blocked_causes"]==["NONZERO_CROP_ORIGIN"] else prior["status"]
    issues=bounds_diagnostics(row)
    bad={v["index"] for v in issues if "index" in v}
    global_bad=any("index" not in v for v in issues)
    bags=source_bags(groups)
    native_page=None
    matches=None
    if raw is not None:
        glyphs,_,_=inventory(raw)
        native_page=bag_of(glyphs,glyphs)
        _,matches,_,_=recover(groups,native_lines(raw))
    bag_by_region={e["region"]:e for e in prior.get("bag_evidence",[])}
    adjacent={}
    for item in prior.get("candidate_evidence",[]):
        adjacent.setdefault(item["region"],[]).append(item)
    records=[]
    for i,(cat,box,group,bag) in enumerate(zip(row["category_id"],row["bboxes"],groups,bags)):
        record={"region":i,"category":cat,"raw_xywh":box,"cells":len(group),
                "pdf_sha256":prior["prior"].get("pdf_sha256"),
                "pdf_cohort":cohort,"source_bounds":"INVALID" if global_bad or i in bad else "VALID",
                "source_codepoints":sum(bag.values()),"reference_status":"NOT_ADOPTED",
                "sequence":None,"bag":bag_by_region.get(i),"adjacent_line_candidates":adjacent.get(i,[]),
                "deficit":None}
        if matches is not None:
            record["sequence"]=sequence_evidence(row,i,matches,points)
            record["deficit"]=deficit(bag,native_page)
            require(record["bag"] is not None,"Missing prior bag evidence")
        record["review_flags"]=review_flags(record)
        records.append(record)
    return records


def ledger_summary(records):
    totals={}
    for r in records:
        kind="formula" if r["category"]==3 else "other"
        key=r["role"]+":"+r["pdf_cohort"]+":"+kind
        out=totals.setdefault(key,Counter())
        out["regions"]+=1
        out["cells"]+=r["cells"]
        out["source_codepoints"]+=r["source_codepoints"]
        out["review_regions"]+=bool(r["review_flags"])
        out["invalid_bounds_regions"]+=r["source_bounds"]=="INVALID"
        if r["sequence"] is not None:
            out["sequence_evaluated_regions"]+=1
            out["sequence_matched"]+=r["sequence"].get("matched",0)
            out["sequence_contained"]+=r["sequence"].get("contained",0)
        if r["deficit"] is not None:
            d=r["deficit"]
            out["page_deficit"]+=d["page_deficit"]
            for label,counts in (("absent",d["absent_categories"]),("insufficient",d["insufficient_multiplicity_categories"])):
                for category,n in counts.items():
                    out[label+":"+category]+=n
        if r["bag"] is not None:
            b=r["bag"]
            out["bag_candidates"]+=b["status"]=="TEXT_ONLY_CANDIDATE"
            comp=b.get("geometry_conditioned_composition")
            if comp:
                out["region_shared"]+=comp["shared_codepoints"]
        out["adjacent_candidates"]+=sum(e["status"]=="DIAGNOSTIC_ONLY" for e in r["adjacent_line_candidates"])
    for out in totals.values():
        require(sum(v for k,v in out.items() if k.startswith(("absent:","insufficient:")))==out["page_deficit"],"Deficit accounting mismatch")
        require(out["sequence_matched"]<=out["cells"],"Sequence denominator exceeded")
    return {k:dict(v) for k,v in totals.items()}


def inspect(row):
    import pymupdf
    out=previous_inspect(row)
    if out["status"]!="DIAGNOSTIC_ONLY" and out["blocked_causes"]!=["NONZERO_CROP_ORIGIN"]:
        out["region_ledger"]=make_ledger(row,out)
        return out
    with pymupdf.open(stream=row["pdf"],filetype="pdf") as doc:
        page=doc[0]
        raw=page.get_text("rawdict",flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        out["region_ledger"]=make_ledger(row,out,raw,(page.rect.width,page.rect.height))
    return out


def run(root):
    import pyarrow.parquet as pq
    plan=json.loads(PLAN.read_text())
    prev=json.loads(SHARD_PLAN.read_text())
    root.mkdir(parents=True,exist_ok=False)
    report={"revision":plan["revision"],"plan_sha256":hashlib.sha256(PLAN.read_bytes()).hexdigest(),
            "shards":[],"samples":[],"adoption":"BLOCKED","detector_evaluation":"NOT_EVALUATED",
            "holdout":"NOT_EVALUATED","independent_review":"PENDING","rights":"PENDING","default_changed":False}
    counts=Counter()
    statuses=Counter()
    causes=Counter()
    seen=set()
    totals={}
    baselines={}
    crops={}
    diagnostic=Counter()
    order_totals={}
    candidate_totals={}
    bag_totals={}
    ledger=[]
    for s,spec in enumerate(prev["shards"]):
        require(spec["path"].startswith("data/train-"),"Non-training data forbidden")
        path=root/Path(spec["path"]).name
        size=download(resolve(prev["source"],spec),path,spec["sha256"],spec["bytes"])
        require(size==spec["bytes"],"Byte count changed")
        parquet=pq.ParquetFile(path)
        roles={}
        for row in rows(parquet,["metadata","category_id"]):
            m=row["metadata"]
            if m["doc_category"]=="scientific_articles":
                roles.setdefault(m["page_hash"],set()).add(3 in row["category_id"])
        invalid=0
        for idx,row in enumerate(rows(parquet,["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            m=row["metadata"]
            problems=bounds_diagnostics(row)
            invalid+=bool(problems)
            role="positive" if 3 in row["category_id"] else "negative"
            targets=[]
            if m["doc_category"]=="scientific_articles" and not problems and len(roles.get(m["page_hash"],()))==1 and m["page_hash"] not in seen and counts[role]<30:
                targets.append(role)
                seen.add(m["page_hash"])
                counts[role]+=1
            if s==0 and idx<40:
                targets.append("prior_shard_diagnostic")
            for target in targets:
                entry=inspect(row)
                report["samples"].append({"shard":spec["path"],"row":idx,"role":target,**entry})
                statuses[entry["status"]]+=1
                causes.update(entry["blocked_causes"])
                diagnostic.update(entry.get("recovery",{}))
                for record in entry.pop("region_ledger"):
                    identity=[spec["path"],idx,m["page_hash"],record["region"]]
                    record.update(shard=spec["path"],row=idx,page_hash=m["page_hash"],role=target,
                                  region_id=hashlib.sha256(json.dumps(identity,separators=(",",":")).encode()).hexdigest())
                    ledger.append(record)
                cohort=("CROP_DIAGNOSTIC" if entry["blocked_causes"]==["NONZERO_CROP_ORIGIN"] else entry["status"])
                accumulate(bag_totals,target+":"+cohort,entry.get("bag_metrics",{}))
                for kind,values in entry.get("order_metrics",{}).items():
                    order_totals.setdefault(target+":"+kind,Counter()).update(values)
                for kind,values in entry.get("candidate_metrics",{}).items():
                    candidate_totals.setdefault(target+":"+kind,Counter()).update(values)
                accumulate(totals,target,entry.get("metrics",{}))
                accumulate(baselines,target,entry.get("baseline_metrics",{}))
                for name,values in entry.get("crop_hypotheses",{}).items():
                    accumulate(crops,name,values)
        require(invalid==spec["expected_invalid_rows"],"Prior invalid row count changed")
        report["shards"].append({"path":spec["path"],"sha256":spec["sha256"],"bytes_verified":size,"invalid_rows":invalid})
        path.unlink()
    require(counts=={"positive":30,"negative":30},"Prior sample count changed")
    require(statuses=={"DIAGNOSTIC_ONLY":93,"BLOCKED":7},"Prior status changed")
    require(causes=={"NONZERO_CROP_ORIGIN":5,"NO_NATIVE_WORDS":2},"Prior blocked causes changed")
    b=baselines["positive:formula"]
    require(b["cells"]==3056 and b["MATCHED"]==999 and b["region_contains_native_center"]==990,"R1D6 baseline changed")
    for key,base in baselines.items():
        new=totals[key]
        require(new["cells"]==base["cells"],"Denominator changed")
        require(new["MATCHED"]-base["MATCHED"]==new["recovered_cells"],"Recovery accounting mismatch")
    require(diagnostic["gaps"]==1019 and diagnostic["order_or_line_mismatch"]==762,"R1D7 gap counts changed")
    require(totals["positive:formula"]["MATCHED"]==1011,"R1D7 formula count changed")
    combined=Counter()
    for values in order_totals.values():
        combined.update(values)
    require(sum(combined[k] for k in CLASSES)==1019,"Gap partition mismatch")
    require(sum(combined[k] for k in CLASSES if k!="SAME_LINE_FORWARD")==762,"Order/line partition mismatch")
    report["order_metrics"]={k:dict(v) for k,v in order_totals.items()}
    report["order_aggregate"]=dict(combined)
    report["candidate_metrics"]={k:candidate_summary(v) for k,v in candidate_totals.items()}
    report["bag_metrics"]={k:bag_summary(v) for k,v in bag_totals.items()}
    require(len({r["region_id"] for r in ledger})==len(ledger),"Duplicate region identity")
    report["region_ledger"]=ledger
    report["ledger_summary"]=ledger_summary(ledger)
    formula=report["ledger_summary"]["positive:DIAGNOSTIC_ONLY:formula"]
    require(formula["regions"]==84 and formula["cells"]==3056 and formula["sequence_matched"]==1011,"Prior formula sample replay mismatch")
    require(formula["source_codepoints"]==7684 and formula["region_shared"]==4499 and formula["page_deficit"]==2656 and formula["bag_candidates"]==4,"Prior bag evidence replay mismatch")
    report.update(prior_replay="PASS_COUNTS_ONLY",sample_status=dict(statuses),blocked_causes=dict(causes),
                  baseline_metrics={k:summarize(v) for k,v in baselines.items()},
                  sequence_metrics={k:summarize(v) for k,v in totals.items()},
                  crop_metrics={k:summarize(v) for k,v in crops.items()},recovery_diagnostics=dict(diagnostic),
                  limitations=["Source region order and native line order are unverified hypotheses.",
                               "Exact text matches are diagnostic, not independent ground truth.",
                               "Adjacent-line candidates are diagnostic only, never merged with R1D7.",
                               "Collisions are checked against R1D6 anchors and candidate proposals, not R1D7 recovered glyphs.",
                               "Bag equality does not establish character identity or semantic equivalence.",
                               "Geometry-conditioned composition is descriptive, not independent validation.",
                               "Evidence channels share source annotation and MuPDF; no independence claim or combined score.",
                               "Ledger is for review, not independently verified gold.",
                               "No adoption; independent review and rights pending; archived page identities not compared."])
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    report=run(a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in report.items() if k not in ("samples","region_ledger")},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
