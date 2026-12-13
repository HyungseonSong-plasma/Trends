"""Recover only exact, uniquely bounded text gaps without coordinate matching."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,pdf_audit,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN,valid_rect
from verification.doclaynet_characters.runner import compact,native_lines,block_causes,summarize
from verification.doclaynet_context.runner import source_windows,unique_occurrence,boundary,correspond,evaluate,accumulate

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d7/sequence_plan.json"


def glyph_ids(span,lines):
    line,a,b=span
    return {(line,j) for j in range(a,b+1) if compact(lines[line][2][j]["c"])}


def rect(span,lines):
    line,a,b=span
    boxes=[c["bbox"] for c in lines[line][2][a:b+1] if compact(c["c"])]
    if not boxes or any(not valid_rect(r) for r in boxes):
        return None
    return [min(r[0] for r in boxes),min(r[1] for r in boxes),
            max(r[2] for r in boxes),max(r[3] for r in boxes)]


def baseline_spans(groups,lines):
    # Reconstruct provenance of the frozen R1D6 proposals from text alone.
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
    owners=defaultdict(set)
    for key,spans in proposals.items():
        for span in spans:
            for glyph in glyph_ids(span,lines):
                owners[glyph].add(key)
    accepted={}
    for key,spans in proposals.items():
        if len(spans)!=1:
            continue
        span=next(iter(spans))
        if any(len(owners[g])!=1 for g in glyph_ids(span,lines)):
            continue
        if rect(span,lines) is not None:
            accepted[key]=span
    baseline=correspond(groups,lines)
    require(set(accepted)=={k for k,v in baseline.items() if v[0]=="MATCHED"},"Baseline identity drift")
    require(all(rect(v,lines)==baseline[k][1] for k,v in accepted.items()),"Baseline rectangle drift")
    return baseline,accepted


def recover(groups,lines):
    baseline,accepted=baseline_spans(groups,lines)
    proposals=defaultdict(set)
    diagnostics=Counter()
    for g,group in enumerate(groups):
        anchors=sorted(i for region,i in accepted if region==g)
        for left,right in zip(anchors,anchors[1:]):
            if right==left+1:
                continue
            diagnostics["gaps"]+=1
            l,_,a=accepted[(g,left)]
            r,b,_=accepted[(g,right)]
            if l!=r or a>=b:
                diagnostics["order_or_line_mismatch"]+=1
                continue
            text,refs,_=lines[l]
            # refs are monotone glyph indexes; obtain exact normalized gap.
            begin=next((i for i,v in enumerate(refs) if v>a),len(refs))
            end=next((i for i,v in enumerate(refs) if v>=b),len(refs))
            parts=[compact(c["text"]) for c in group[left+1:right]]
            if not all(parts) or text[begin:end]!="".join(parts):
                diagnostics["text_mismatch"]+=1
                continue
            spans=[]
            pos=begin
            for i,part in enumerate(parts,left+1):
                stop=pos+len(part)
                if not (boundary(refs,pos) and boundary(refs,stop)):
                    break
                spans.append(((g,i),(l,refs[pos],refs[stop-1])))
                pos=stop
            if len(spans)!=len(parts):
                diagnostics["glyph_boundary_mismatch"]+=1
                continue
            diagnostics["exact_gaps"]+=1
            for key,span in spans:
                proposals[key].add(span)
    occupied=defaultdict(set)
    for key,span in accepted.items():
        for glyph in glyph_ids(span,lines):
            occupied[glyph].add(key)
    for key,spans in proposals.items():
        for span in spans:
            for glyph in glyph_ids(span,lines):
                occupied[glyph].add(key)
    result=dict(baseline)
    recovered=set()
    for key,spans in proposals.items():
        require(key not in accepted,"Recovery attempted to overwrite baseline")
        if len(spans)!=1:
            diagnostics["conflicting_cells"]+=1
            continue
        span=next(iter(spans))
        if any(len(occupied[g])!=1 for g in glyph_ids(span,lines)):
            diagnostics["colliding_cells"]+=1
            continue
        box=rect(span,lines)
        if box is None:
            diagnostics["invalid_geometry_cells"]+=1
            continue
        result[key]=("MATCHED",box)
        recovered.add(key)
    diagnostics["recovered_cells"]=len(recovered)
    require(all(result[k]==baseline[k] for k in accepted),"Baseline matches changed")
    return baseline,result,recovered,dict(diagnostics)


def inspect(row):
    import pymupdf
    prior=pdf_audit(row)
    causes=block_causes(prior)
    out={"prior":prior,"status":prior["status"],"blocked_causes":causes}
    if prior["status"]!="DIAGNOSTIC_ONLY" and causes!=["NONZERO_CROP_ORIGIN"]:
        return out
    with pymupdf.open(stream=row["pdf"],filetype="pdf") as doc:
        p=doc[0]
        raw=p.get_text("rawdict",flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        points=(p.rect.width,p.rect.height)
        baseline,result,recovered,diagnostics=recover(row["pdf_cells"],native_lines(raw))
        out["recovery"]=diagnostics
        if prior["status"]=="DIAGNOSTIC_ONLY":
            out["baseline_metrics"]=evaluate(row,baseline,points)
            out["metrics"]=evaluate(row,result,points)
            for g,i in recovered:
                kind="formula" if row["category_id"][g]==3 else "other"
                out["metrics"][kind]["recovered_cells"]=out["metrics"][kind].get("recovered_cells",0)+1
        else:
            media=(p.mediabox.width,p.mediabox.height)
            origin=tuple(p.cropbox_position)
            out["crop_hypotheses"]={"crop_relative_scale":evaluate(row,result,points),
                                    "media_scale_minus_crop_origin":evaluate(row,result,media,origin)}
            out["crop_status"]="DIAGNOSTIC_ONLY_NOT_ADOPTED"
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
    report.update(prior_replay="PASS_COUNTS_ONLY",sample_status=dict(statuses),blocked_causes=dict(causes),
                  baseline_metrics={k:summarize(v) for k,v in baselines.items()},
                  sequence_metrics={k:summarize(v) for k,v in totals.items()},
                  crop_metrics={k:summarize(v) for k,v in crops.items()},recovery_diagnostics=dict(diagnostic),
                  limitations=["Source region order and native line order are unverified hypotheses.",
                               "Exact text matches are diagnostic, not independent ground truth.",
                               "No cross-line recovery or coordinate-based correspondence.",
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
