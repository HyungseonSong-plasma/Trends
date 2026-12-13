"""Replay R1D3 exactly, classify geometry evidence, and quantify alignment."""
import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

from verification.doclaynet_acquisition.runner import download, candidate_box
from verification.doclaynet_audit.runner import bounds_diagnostics, normalize, pdf_audit, rows, resolve, require

PLAN = Path(__file__).resolve().parents[1] / "rev04e05z_r1d4/alignment_plan.json"
HYPOTHESES = ("coco_xywh", "coco_xyxy", "pdf_xywh", "pdf_xyxy")


def valid_rect(rect):
    return len(rect) == 4 and all(isinstance(v,(float,int)) and math.isfinite(v) for v in rect) and rect[2] > rect[0] and rect[3] > rect[1]


def iou(a,b):
    if not valid_rect(a) or not valid_rect(b):
        return 0.0
    inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return inter/((a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter)


def transform(cell, hypothesis, canvas, points):
    if len(cell)!=4 or not all(isinstance(v,(float,int)) and math.isfinite(v) for v in cell):
        return None
    x,y,a,b=cell
    rect=[x,y,x+a,y+b] if hypothesis.endswith("xywh") else list(cell)
    if not valid_rect(rect):
        return None
    if hypothesis.startswith("coco"):
        sx,sy=points[0]/canvas[0],points[1]/canvas[1]
        rect=[rect[0]*sx,rect[1]*sy,rect[2]*sx,rect[3]*sy]
    return rect


def contained(rect, point):
    return rect[0]<=point[0]<=rect[2] and rect[1]<=point[1]<=rect[3]


def center(rect):
    return ((rect[0]+rect[2])/2,(rect[1]+rect[3])/2)


def classify_issue(issue, area, tol, area_tol):
    kind=issue["kind"]
    if kind!="OUTSIDE_CANVAS":
        return kind, None
    box=issue["raw_xywh"]
    w,h=issue["canvas"]
    x,y,a,b=box
    err_wh,err_xy=issue["polygon_xywh_max_delta"],issue["polygon_xyxy_max_delta"]
    area_wh=a*b
    area_xy=(a-x)*(b-y) if a>x and b>y else None
    def agrees(v):
        return v is not None and isinstance(area,(float,int)) and math.isfinite(area) and abs(v-area)<=area_tol*max(abs(v),abs(area),1)
    detail={"raw_area":area,"xywh_area":area_wh,"xyxy_area":area_xy,"area_matches_xywh":agrees(area_wh),
            "area_matches_xyxy":agrees(area_xy),"overflow_max_px":max(issue["overflow_ltrb_order_left_top_right_bottom"])}
    xyxy_fits=0<=x<a<=w and 0<=y<b<=h
    if err_wh is not None and err_wh<=tol and agrees(area_wh):
        return "XYWH_POLYGON_AREA_AGREE_OUTSIDE_CANVAS",detail
    if err_xy is not None and err_xy<=tol and agrees(area_xy) and xyxy_fits and not (err_wh is not None and err_wh<=tol and agrees(area_wh)):
        return "XYXY_CONVENTION_SUPPORTED",detail
    if err_wh is not None and err_wh<=tol:
        return "XYWH_POLYGON_AGREE_AREA_UNCONFIRMED",detail
    if max(issue["overflow_ltrb_order_left_top_right_bottom"])<=tol:
        return "SMALL_OVERFLOW_UNRESOLVED",detail
    return "UNRESOLVED_GEOMETRY",detail


def anchor_metrics(row, words, points):
    m=row["metadata"]
    canvas=(m["coco_width"],m["coco_height"])
    index={}
    for word in words:
        k=normalize(word[4])
        if k:
            index.setdefault(k,[]).append(word[:4])
    cells=Counter(normalize(c["text"]) for group in row["pdf_cells"] for c in group)
    metrics={k:Counter() for k in ("formula","other")}
    for box,cat,group in zip(row["bboxes"],row["category_id"],row["pdf_cells"]):
        key="formula" if cat==3 else "other"
        out=metrics[key]
        region=candidate_box(box,canvas,points)
        for c in group:
            out["cells"]+=1
            text=normalize(c["text"])
            if len(text)<2:
                out["short_or_empty"]+=1
                continue
            if cells[text]!=1:
                out["nonunique_cell"]+=1
                continue
            hits=index.get(text,[])
            if len(hits)!=1:
                out["missing_or_nonunique_word"]+=1
                continue
            word=hits[0]
            if not valid_rect(word):
                out["invalid_word_geometry"]+=1
                continue
            out["matched"]+=1
            out["word_center_in_region"]+=int(contained(region,center(word)))
            for h in HYPOTHESES:
                rect=transform(c["bbox"],h,canvas,points)
                if rect is None:
                    out[h+"_invalid"]+=1
                    continue
                out[h+"_valid"]+=1
                score=iou(rect,word)
                out[h+"_iou_sum"]+=score
                out[h+"_iou_ge_05"]+=int(score>=0.5)
                out[h+"_cell_center_in_region"]+=int(contained(region,center(rect)))
    return {k:dict(v) for k,v in metrics.items()}


def metrics_summary(counts):
    result=dict(counts)
    def ratio(n,d):
        return n/d if d else None
    result["match_coverage"]=ratio(counts.get("matched",0),counts.get("cells",0))
    result["word_containment_rate"]=ratio(counts.get("word_center_in_region",0),counts.get("matched",0))
    for h in HYPOTHESES:
        n=counts.get(h+"_valid",0)
        result[h+"_mean_iou"]=ratio(counts.get(h+"_iou_sum",0),n)
        result[h+"_iou_ge_05_rate"]=ratio(counts.get(h+"_iou_ge_05",0),n)
    return result


def diagnose_pdf(row):
    import pymupdf
    original=pdf_audit(row)
    report={"prior_diagnostic":original,"status":original["status"],"causes":[]}
    if original["status"]=="BLOCKED":
        report["causes"].append(original.get("reason","UNKNOWN"))
    if original.get("mupdf_warnings"):
        report["warnings_present"]=True
    if original["status"]!="DIAGNOSTIC_ONLY":
        return report
    try:
        with pymupdf.open(stream=row["pdf"],filetype="pdf") as doc:
            p=doc[0]
            metrics=anchor_metrics(row,p.get_text("words"),[p.rect.width,p.rect.height])
        # Reconcile the independently counted region matches with the earlier audit.
        prior=original["anchors"]
        for kind in ("formula","other"):
            require(metrics[kind].get("matched",0)==prior.get(kind+"_anchors",0),"Prior anchor denominator mismatch")
            require(metrics[kind].get("word_center_in_region",0)==prior.get(kind+"_contained",0),"Prior containment mismatch")
        report["metrics"]=metrics
    except (ValueError,TypeError,KeyError,RuntimeError) as exc:
        report["status"]="ALIGNMENT_DIAGNOSTIC_BLOCKED"
        report["causes"].append(str(exc))
    return report


def run(root, plan):
    import pyarrow.parquet as pq
    root.mkdir(parents=True,exist_ok=False)
    protocol=plan["protocol"]
    report={"revision":plan["revision"],"plan_sha256":hashlib.sha256(PLAN.read_bytes()).hexdigest(),
            "shards":[],"samples":[],"rights":plan["rights"],"adoption":"BLOCKED",
            "detector_evaluation":"NOT_EVALUATED","holdout":"NOT_EVALUATED","alignment":"DIAGNOSTIC_ONLY","default_changed":False}
    seen=set()
    roles_count=Counter()
    issue_counts=Counter()
    blocked=Counter()
    prior_status=Counter()
    aggregate={}
    for s, spec in enumerate(plan["shards"]):
        require(spec["path"].startswith("data/train-"),"Non-training data forbidden")
        path=root/Path(spec["path"]).name
        size=download(resolve(plan["source"],spec),path,spec["sha256"],spec["bytes"])
        require(size==spec["bytes"],"Pinned byte count changed")
        parquet=pq.ParquetFile(path)
        shard={"path":spec["path"],"bytes_verified":size,"sha256":spec["sha256"],"invalid_rows":[]}
        roles={}
        for row in rows(parquet,["metadata","category_id"]):
            m=row["metadata"]
            if m["doc_category"]=="scientific_articles":
                roles.setdefault(m["page_hash"],set()).add(3 in row["category_id"])
        count=0
        for idx,row in enumerate(rows(parquet,["metadata","category_id","bboxes","segmentation","area","pdf_cells","pdf"])):
            count+=1
            m=row["metadata"]
            problems=bounds_diagnostics(row)
            if problems:
                issues=[]
                for issue in problems:
                    i=issue.get("index",-1)
                    area=row["area"][i] if 0<=i<len(row["area"]) else None
                    label,evidence=classify_issue(issue,area,protocol["tolerance_px"],protocol["area_relative_tolerance"])
                    issue_counts[label]+=1
                    issues.append({**issue,"classification":label,"evidence":evidence})
                shard["invalid_rows"].append({"row":idx,"page_hash":m["page_hash"],"issues":issues})
            role="positive" if 3 in row["category_id"] else "negative"
            targets=[]
            if m["doc_category"]=="scientific_articles" and not problems and len(roles.get(m["page_hash"],()))==1 and m["page_hash"] not in seen and roles_count[role]<30:
                targets.append(role)
                seen.add(m["page_hash"])
                roles_count[role]+=1
            if s==0 and idx<40:
                targets.append("prior_shard_diagnostic")
            for target in targets:
                entry=diagnose_pdf(row)
                report["samples"].append({"shard":spec["path"],"row":idx,"role":target,**entry})
                prior_status[entry["prior_diagnostic"]["status"]]+=1
                for reason in entry["causes"]:
                    blocked[reason]+=1
                for kind, values in entry.get("metrics",{}).items():
                    aggregate.setdefault(target+":"+kind,Counter()).update(values)
        require(count==964,"Prior row count changed")
        require(len(shard["invalid_rows"])==spec["expected_invalid_rows"],"Prior invalid row count changed")
        shard["rows"]=count
        report["shards"].append(shard)
        path.unlink()
    require(roles_count=={"positive":30,"negative":30},"Prior selection count changed")
    require(prior_status=={"DIAGNOSTIC_ONLY":93,"BLOCKED":7},"Prior PDF outcome changed")
    report["prior_replay"]="PASS_COUNTS_ONLY"
    report["issue_classifications"]=dict(issue_counts)
    report["blocked_reasons"]=dict(blocked)
    report["prior_sample_status"]=dict(prior_status)
    report["alignment_metrics"]={k:metrics_summary(v) for k,v in aggregate.items()}
    report["limitations"]=["Exact sample counts replayed, not compared to archived per-page identities.",
        "Matched text is selective and not a complete gold reference; cell bbox hypotheses are reported independently, not chosen or fitted.",
        "Polygon/area consistency diagnoses source geometry, not annotation author intent.",
        "Independent reference inspection and source rights clearance remain necessary."]
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    report=run(a.temporary_root,json.loads(PLAN.read_text()))
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in report.items() if k not in ("samples","shards")},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
