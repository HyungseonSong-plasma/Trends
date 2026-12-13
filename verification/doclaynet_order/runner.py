"""Audit native line/block ordering without promoting candidate correspondences."""
import argparse
import hashlib
import json
from collections import Counter,defaultdict
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN,center,contained,iou
from verification.doclaynet_characters.runner import compact,native_lines,summarize
from verification.doclaynet_context.runner import boundary,map_box,accumulate
from verification.doclaynet_sequence.runner import baseline_spans,glyph_ids,rect,inspect as previous_inspect

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d8/order_plan.json"
CLASSES=("SAME_LINE_FORWARD","SAME_LINE_REVERSED_OR_OVERLAP",
         "CROSS_LINE_ADJACENT_SAME_BLOCK","CROSS_LINE_NONADJACENT_SAME_BLOCK",
         "CROSS_BLOCK_FORWARD","CROSS_LINE_REVERSED")


def line_metadata(raw):
    result=[]
    for b,block in enumerate(raw["blocks"]):
        for i,line in enumerate(block.get("lines",[])):
            spans=[s for j,s in enumerate(line["spans"]) for _ in s["chars"]]
            span_ids=[j for j,s in enumerate(line["spans"]) for _ in s["chars"]]
            result.append({"block":b,"line":i,"span_ids":span_ids})
    return result


def classify(left,right,meta):
    l,_,a=left
    r,b,_=right
    if l==r:
        return "SAME_LINE_FORWARD" if a<b else "SAME_LINE_REVERSED_OR_OVERLAP"
    if l>r:
        return "CROSS_LINE_REVERSED"
    if meta[l]["block"]!=meta[r]["block"]:
        return "CROSS_BLOCK_FORWARD"
    if meta[r]["line"]==meta[l]["line"]+1:
        return "CROSS_LINE_ADJACENT_SAME_BLOCK"
    return "CROSS_LINE_NONADJACENT_SAME_BLOCK"


def adjacent_candidate(parts,left,right,lines,meta):
    if classify(left,right,meta)!="CROSS_LINE_ADJACENT_SAME_BLOCK":
        return "INELIGIBLE",[]
    if not parts or not all(parts):
        return "EMPTY_SOURCE",[]
    l,_,a=left
    r,b,_=right
    lt,lr,_=lines[l]
    rt,rr,_=lines[r]
    start=next((i for i,v in enumerate(lr) if v>a),len(lr))
    end=next((i for i,v in enumerate(rr) if v>=b),len(rr))
    suffix,prefix=lt[start:],rt[:end]
    joined=suffix+prefix
    if joined!="".join(parts):
        return "TEXT_MISMATCH",[]
    cut=len(suffix)
    pos=0
    result=[]
    for part in parts:
        stop=pos+len(part)
        if pos<cut<stop:
            return "CELL_CROSSES_LINE",[]
        if stop<=cut:
            line,refs,first,last=l,lr,start+pos,start+stop
        else:
            line,refs,first,last=r,rr,pos-cut,stop-cut
        if not (boundary(refs,first) and boundary(refs,last)):
            return "GLYPH_BOUNDARY_MISMATCH",[]
        result.append((line,refs[first],refs[last-1]))
        pos=stop
    return "EXACT_CANDIDATE",result


def order_audit(row,raw,points):
    lines=native_lines(raw)
    meta=line_metadata(raw)
    require(len(lines)==len(meta),"Native line metadata mismatch")
    groups=row["pdf_cells"]
    _,anchors=baseline_spans(groups,lines)
    counts={k:Counter() for k in ("formula","other")}
    proposals=defaultdict(set)
    occupied=defaultdict(set)
    for key,span in anchors.items():
        for glyph in glyph_ids(span,lines):
            occupied[glyph].add(key)
    for g,group in enumerate(groups):
        out=counts["formula" if row["category_id"][g]==3 else "other"]
        indices=sorted(i for region,i in anchors if region==g)
        for left,right in zip(indices,indices[1:]):
            a,b=anchors[(g,left)],anchors[(g,right)]
            label=classify(a,b,meta)
            out["anchor_pairs"]+=1
            if label in ("SAME_LINE_REVERSED_OR_OVERLAP","CROSS_LINE_REVERSED"):
                out["anchor_order_violations"]+=1
            if right==left+1:
                continue
            out[label]+=1
            out["gap_cells"]+=right-left-1
            if a[0]==b[0]:
                same_span=meta[a[0]]["span_ids"][a[2]]==meta[b[0]]["span_ids"][b[1]]
                out["same_span_gap" if same_span else "cross_span_same_line_gap"]+=1
            if label!="CROSS_LINE_ADJACENT_SAME_BLOCK":
                continue
            status,spans=adjacent_candidate([compact(c["text"]) for c in group[left+1:right]],a,b,lines,meta)
            out["adjacent_"+status]+=1
            for i,span in enumerate(spans,left+1):
                proposals[(g,i)].add(span)
    for key,spans in proposals.items():
        for span in spans:
            for glyph in glyph_ids(span,lines):
                occupied[glyph].add(key)
    m=row["metadata"]
    canvas=(m["coco_width"],m["coco_height"])
    metrics={k:Counter() for k in ("formula","other")}
    evidence=[]
    for key,spans in sorted(proposals.items()):
        g,i=key
        out=metrics["formula" if row["category_id"][g]==3 else "other"]
        out["proposed_cells"]+=1
        entry={"region":g,"cell":i}
        if len(spans)!=1:
            out["conflicting"]+=1
            entry["status"]="CONFLICTING"
        else:
            span=next(iter(spans))
            entry["native_span"]=list(span)
            if any(len(occupied[glyph])!=1 for glyph in glyph_ids(span,lines)):
                out["collision"]+=1
                entry["status"]="COLLISION"
            else:
                native=rect(span,lines)
                source=map_box(groups[g][i]["bbox"],canvas,points)
                region=map_box(row["bboxes"][g],canvas,points)
                if native is None or source is None or region is None:
                    out["invalid_geometry"]+=1
                    entry["status"]="INVALID_GEOMETRY"
                else:
                    score=iou(native,source)
                    inside=contained(region,center(native))
                    out["diagnostic_candidates"]+=1
                    out["iou_sum"]+=score
                    out["iou_ge_05"]+=int(score>=.5)
                    out["contained"]+=int(inside)
                    entry.update(status="DIAGNOSTIC_ONLY",iou=score,contained=inside)
        evidence.append(entry)
    return ({k:dict(v) for k,v in counts.items()},{k:dict(v) for k,v in metrics.items()},evidence)


def candidate_summary(counts):
    n=counts["diagnostic_candidates"]
    require(sum(counts[k] for k in ("diagnostic_candidates","conflicting","collision","invalid_geometry"))==counts["proposed_cells"],"Candidate accounting mismatch")
    return {**counts,"mean_iou":counts["iou_sum"]/n if n else None,
            "iou_ge_05_rate":counts["iou_ge_05"]/n if n else None,
            "containment":counts["contained"]/n if n else None}


def inspect(row):
    import pymupdf
    out=previous_inspect(row)
    if out["status"]!="DIAGNOSTIC_ONLY" and out["blocked_causes"]!=["NONZERO_CROP_ORIGIN"]:
        return out
    with pymupdf.open(stream=row["pdf"],filetype="pdf") as doc:
        page=doc[0]
        raw=page.get_text("rawdict",flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        order,candidates,evidence=order_audit(row,raw,(page.rect.width,page.rect.height))
    out.update(order_metrics=order,candidate_metrics=candidates,candidate_evidence=evidence)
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
    report.update(prior_replay="PASS_COUNTS_ONLY",sample_status=dict(statuses),blocked_causes=dict(causes),
                  baseline_metrics={k:summarize(v) for k,v in baselines.items()},
                  sequence_metrics={k:summarize(v) for k,v in totals.items()},
                  crop_metrics={k:summarize(v) for k,v in crops.items()},recovery_diagnostics=dict(diagnostic),
                  limitations=["Source region order and native line order are unverified hypotheses.",
                               "Exact text matches are diagnostic, not independent ground truth.",
                               "Adjacent-line candidates are diagnostic only, never merged with R1D7.",
                               "Collisions are checked against R1D6 anchors and candidate proposals, not R1D7 recovered glyphs.",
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
    print(json.dumps({k:v for k,v in report.items() if k!="samples"},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
