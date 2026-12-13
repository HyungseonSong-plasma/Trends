"""Replay the fixed R1D4 development sample with character-level anchors."""
import argparse
import hashlib
import json
import unicodedata
from collections import Counter
from pathlib import Path

from verification.doclaynet_acquisition.runner import download, candidate_box
from verification.doclaynet_audit.runner import bounds_diagnostics, pdf_audit, require, resolve, rows
from verification.doclaynet_alignment.runner import PLAN as PRIOR_PLAN, iou, valid_rect, center, contained, transform

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d5/character_plan.json"


def compact(text):
    return "".join(c for c in unicodedata.normalize("NFKC",text) if not c.isspace())


def native_lines(raw):
    lines=[]
    for block in raw["blocks"]:
        for line in block.get("lines",[]):
            chars=[c for s in line["spans"] for c in s["chars"]]
            text=[]
            refs=[]
            for idx,c in enumerate(chars):
                norm=compact(c["c"])
                text.append(norm)
                refs.extend([idx]*len(norm))
            lines.append(("".join(text),refs,chars))
    return lines


def find_unique(query, lines):
    hits=[]
    for text,refs,chars in lines:
        start=0
        while True:
            j=text.find(query,start)
            if j<0:
                break
            end=j+len(query)
            start=j+1
            # Do not accept a substring inside a single normalized source glyph.
            if (j and refs[j-1]==refs[j]) or (end<len(refs) and refs[end-1]==refs[end]):
                continue
            hits.append((refs[j],refs[end-1],chars))
            if len(hits)>1:
                return "AMBIGUOUS_NATIVE",None
    if not hits:
        return "NO_NATIVE_MATCH",None
    a,b,chars=hits[0]
    boxes=[c["bbox"] for c in chars[a:b+1] if compact(c["c"])]
    if not boxes or any(not valid_rect(r) for r in boxes):
        return "INVALID_NATIVE_GEOMETRY",None
    return "MATCHED",[min(r[0] for r in boxes),min(r[1] for r in boxes),max(r[2] for r in boxes),max(r[3] for r in boxes)]


def metrics(row,raw,points):
    lines=native_lines(raw)
    canvas=(row["metadata"]["coco_width"],row["metadata"]["coco_height"])
    freq=Counter(compact(c["text"]) for group in row["pdf_cells"] for c in group)
    out={k:Counter() for k in ("formula","other")}
    for box,cat,group in zip(row["bboxes"],row["category_id"],row["pdf_cells"]):
        counts=out["formula" if cat==3 else "other"]
        region=candidate_box(box,canvas,points)
        for cell in group:
            counts["cells"]+=1
            key=compact(cell["text"])
            if not key:
                counts["EMPTY"]+=1
                continue
            if freq[key]!=1:
                counts["AMBIGUOUS_SOURCE"]+=1
                continue
            status,native=find_unique(key,lines)
            counts[status]+=1
            if status!="MATCHED":
                continue
            counts["region_contains_native_center"]+=int(contained(region,center(native)))
            source=transform(cell["bbox"],"coco_xywh",canvas,points)
            if source is None:
                counts["INVALID_CELL_GEOMETRY"]+=1
                continue
            counts["valid_cell_geometry"]+=1
            score=iou(native,source)
            counts["iou_sum"]+=score
            counts["iou_ge_05"]+=int(score>=.5)
            counts["single_character_matches"]+=int(len(key)==1)
    return {k:dict(v) for k,v in out.items()}


def summarize(c):
    def ratio(a,b):
        return c.get(a,0)/c[b] if c.get(b,0) else None
    return {**c,"coverage":ratio("MATCHED","cells"),"containment":ratio("region_contains_native_center","MATCHED"),
            "mean_iou":ratio("iou_sum","valid_cell_geometry"),"iou_ge_05_rate":ratio("iou_ge_05","valid_cell_geometry")}


def block_causes(prior):
    if prior["status"]!="BLOCKED":
        return []
    causes=[]
    if prior.get("rotation",0)!=0:
        causes.append("ROTATION")
    if any(abs(v)>=1e-6 for v in prior.get("crop_origin",[])):
        causes.append("NONZERO_CROP_ORIGIN")
    if prior.get("word_count")==0:
        causes.append("NO_NATIVE_WORDS")
    if not causes:
        causes.append("OTHER:"+prior.get("reason","UNKNOWN"))
    return causes


def inspect(row):
    import pymupdf
    prior=pdf_audit(row)
    result={"prior":prior,"status":prior["status"],"blocked_causes":block_causes(prior)}
    if prior["status"]!="DIAGNOSTIC_ONLY":
        return result
    with pymupdf.open(stream=row["pdf"],filetype="pdf") as doc:
        page=doc[0]
        raw=page.get_text("rawdict",flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        result["metrics"]=metrics(row,raw,[page.rect.width,page.rect.height])
    return result


def run(root):
    import pyarrow.parquet as pq
    plan=json.loads(PLAN.read_text())
    previous=json.loads(PRIOR_PLAN.read_text())
    root.mkdir(parents=True,exist_ok=False)
    report={"revision":plan["revision"],"plan_sha256":hashlib.sha256(PLAN.read_bytes()).hexdigest(),
            "shards":[],"samples":[],"adoption":"BLOCKED","detector_evaluation":"NOT_EVALUATED",
            "holdout":"NOT_EVALUATED","independent_review":"PENDING","rights":"PENDING","default_changed":False}
    counts=Counter()
    status=Counter()
    causes=Counter()
    seen=set()
    totals={}
    old_formula=Counter()
    for s,spec in enumerate(previous["shards"]):
        require(spec["path"].startswith("data/train-"),"Non-training data forbidden")
        path=root/Path(spec["path"]).name
        size=download(resolve(previous["source"],spec),path,spec["sha256"],spec["bytes"])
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
                status[entry["status"]]+=1
                causes.update(entry["blocked_causes"])
                if target=="positive":
                    old_formula.update(entry["prior"].get("anchors",{}))
                for kind,values in entry.get("metrics",{}).items():
                    totals.setdefault(target+":"+kind,Counter()).update(values)
        require(invalid==spec["expected_invalid_rows"],"Prior invalid row count changed")
        report["shards"].append({"path":spec["path"],"sha256":spec["sha256"],"bytes_verified":size,"invalid_rows":invalid})
        path.unlink()
    require(counts=={"positive":30,"negative":30},"Prior sample count changed")
    require(status=={"DIAGNOSTIC_ONLY":93,"BLOCKED":7},"Prior PDF status changed")
    require(old_formula["formula_anchors"]==89 and old_formula["formula_contained"]==88,"Prior anchor counts changed")
    require(totals["positive:formula"]["cells"]==3056,"Prior cell denominator changed")
    report.update(prior_replay="PASS_COUNTS_ONLY",sample_status=dict(status),blocked_causes=dict(causes),
                  alignment_metrics={k:summarize(v) for k,v in totals.items()},
                  previous_formula={"cells":3056,"matched":89,"contained":88},
                  limitations=["No geometry-driven matching or coordinate correction.",
                               "Unique substrings are not guaranteed semantic cell identities; no cross-line sequences.",
                               "Counts replayed, not archived per-page identities; independent review and rights pending."])
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    report=run(a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in report.items() if k!="samples"},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
