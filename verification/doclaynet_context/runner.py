"""Contextual alignment: never use coordinates to resolve text identity."""
import argparse
import hashlib
import json
from collections import Counter,defaultdict
from pathlib import Path

from verification.doclaynet_acquisition.runner import download,candidate_box
from verification.doclaynet_audit.runner import bounds_diagnostics,pdf_audit,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN,valid_rect,center,contained,iou
from verification.doclaynet_characters.runner import compact,native_lines,metrics as prior_metrics,block_causes,summarize

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d6/context_plan.json"


def source_windows(groups):
    windows=defaultdict(list)
    for g,group in enumerate(groups):
        keys=[compact(c["text"]) for c in group]
        for start in range(len(keys)):
            for n in range(1,min(5,len(keys)-start)+1):
                parts=keys[start:start+n]
                if not all(parts):
                    break
                text="".join(parts)
                if n>1 and len(text)<3:
                    continue
                windows[text].append((g,start,parts))
    return windows


def boundary(refs,pos):
    return pos==0 or pos==len(refs) or refs[pos-1]!=refs[pos]


def unique_occurrence(query,lines):
    hits=[]
    for line,(text,refs,chars) in enumerate(lines):
        pos=0
        while True:
            j=text.find(query,pos)
            if j<0:
                break
            pos=j+1
            end=j+len(query)
            if not (boundary(refs,j) and boundary(refs,end)):
                continue
            hits.append((line,j,end))
            if len(hits)>1:
                return None
    return hits[0] if hits else None


def correspond(groups,lines):
    proposals=defaultdict(set)
    for text,windows in source_windows(groups).items():
        if len(windows)!=1:
            continue
        hit=unique_occurrence(text,lines)
        if hit is None:
            continue
        g,start,parts=windows[0]
        line,pos,end=hit
        refs=lines[line][1]
        spans=[]
        for k,part in enumerate(parts):
            stop=pos+len(part)
            if not (boundary(refs,pos) and boundary(refs,stop)):
                break
            spans.append(((g,start+k),(line,refs[pos],refs[stop-1])))
            pos=stop
        if len(spans)==len(parts):
            for key,span in spans:
                proposals[key].add(span)
    # Include conflicting proposals in the collision audit: ambiguous cells may
    # not silently donate glyphs to another cell.
    owners=defaultdict(set)
    for key,spans in proposals.items():
        for line,a,b in spans:
            for j in range(a,b+1):
                if compact(lines[line][2][j]["c"]):
                    owners[(line,j)].add(key)
    result={}
    for g,group in enumerate(groups):
        for i,cell in enumerate(group):
            key=(g,i)
            spans=proposals.get(key,set())
            if not compact(cell["text"]):
                result[key]=("EMPTY",None)
            elif not spans:
                result[key]=("NO_UNIQUE_CONTEXT",None)
            elif len(spans)!=1:
                result[key]=("CONFLICTING_CONTEXT",None)
            else:
                line,a,b=next(iter(spans))
                chars=lines[line][2]
                ids=[j for j in range(a,b+1) if compact(chars[j]["c"])]
                if any(len(owners[(line,j)])!=1 for j in ids):
                    result[key]=("GLYPH_COLLISION",None)
                    continue
                boxes=[chars[j]["bbox"] for j in ids]
                if not boxes or any(not valid_rect(r) for r in boxes):
                    result[key]=("INVALID_NATIVE_GEOMETRY",None)
                    continue
                result[key]=("MATCHED",[min(r[0] for r in boxes),min(r[1] for r in boxes),
                                          max(r[2] for r in boxes),max(r[3] for r in boxes)])
    return result


def map_box(box,canvas,points,offset=(0,0)):
    if len(box)!=4 or not valid_rect([box[0],box[1],box[0]+box[2],box[1]+box[3]]):
        return None
    r=candidate_box(box,canvas,points)
    return [r[0]-offset[0],r[1]-offset[1],r[2]-offset[0],r[3]-offset[1]]


def evaluate(row,matches,points,offset=(0,0)):
    m=row["metadata"]
    canvas=(m["coco_width"],m["coco_height"])
    require(len(row["bboxes"])==len(row["category_id"])==len(row["pdf_cells"]),"Parallel array mismatch")
    out={k:Counter() for k in ("formula","other")}
    for g,(box,cat,group) in enumerate(zip(row["bboxes"],row["category_id"],row["pdf_cells"])):
        counts=out["formula" if cat==3 else "other"]
        region=map_box(box,canvas,points,offset)
        for i,cell in enumerate(group):
            counts["cells"]+=1
            state,native=matches[(g,i)]
            counts[state]+=1
            if state!="MATCHED":
                continue
            if region is None:
                counts["invalid_region"]+=1
            else:
                counts["region_contains_native_center"]+=int(contained(region,center(native)))
            source=map_box(cell["bbox"],canvas,points,offset)
            if source is None:
                counts["INVALID_CELL_GEOMETRY"]+=1
                continue
            counts["valid_cell_geometry"]+=1
            score=iou(native,source)
            counts["iou_sum"]+=score
            counts["iou_ge_05"]+=int(score>=.5)
    return {k:dict(v) for k,v in out.items()}


def inspect(row):
    import pymupdf
    prior=pdf_audit(row)
    result={"prior":prior,"status":prior["status"],"blocked_causes":block_causes(prior)}
    if prior["status"]!="DIAGNOSTIC_ONLY" and result["blocked_causes"]!=["NONZERO_CROP_ORIGIN"]:
        return result
    with pymupdf.open(stream=row["pdf"],filetype="pdf") as doc:
        page=doc[0]
        raw=page.get_text("rawdict",flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        points=(page.rect.width,page.rect.height)
        matches=correspond(row["pdf_cells"],native_lines(raw))
        if prior["status"]=="DIAGNOSTIC_ONLY":
            result["baseline_metrics"]=prior_metrics(row,raw,points)
            result["metrics"]=evaluate(row,matches,points)
        else:
            origin=tuple(page.cropbox_position)
            media=(page.mediabox.width,page.mediabox.height)
            result["crop_geometry"]={"crop_points":points,"media_points":media,"crop_origin":origin,
                                     "media_origin":[page.mediabox.x0,page.mediabox.y0]}
            result["crop_hypotheses"]={"crop_relative_scale":evaluate(row,matches,points),
                                        "media_scale_minus_crop_origin":evaluate(row,matches,media,origin)}
            result["crop_status"]="DIAGNOSTIC_ONLY_NOT_ADOPTED"
    return result


def accumulate(totals,key,metrics):
    for kind,values in metrics.items():
        totals.setdefault(key+":"+kind,Counter()).update(values)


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
    require(b["cells"]==3056 and b["MATCHED"]==171 and b["region_contains_native_center"]==171,"R1D5 baseline changed")
    require(totals["positive:formula"]["cells"]==b["cells"],"Comparison denominator changed")
    for group in list(totals.values())+list(crops.values()):
        require(sum(group[k] for k in ("EMPTY","NO_UNIQUE_CONTEXT","CONFLICTING_CONTEXT","GLYPH_COLLISION","INVALID_NATIVE_GEOMETRY","MATCHED"))==group["cells"],"Cell status accounting mismatch")
    report.update(prior_replay="PASS_COUNTS_ONLY",sample_status=dict(statuses),blocked_causes=dict(causes),
                  baseline_metrics={k:summarize(v) for k,v in baselines.items()},
                  context_metrics={k:summarize(v) for k,v in totals.items()},
                  crop_metrics={k:summarize(v) for k,v in crops.items()},
                  limitations=["Supplied region cell order is a hypothesis, not certified reading order.",
                               "Exact text correspondence is diagnostic and may match accidental substrings.",
                               "Crop hypotheses are fixed and unselected; no text pages remain blocked.",
                               "Independent review and rights remain pending; prior archived page identities not compared."])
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
