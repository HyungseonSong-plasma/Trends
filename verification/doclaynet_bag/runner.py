"""Audit order-independent region composition; never infer glyph identity from bags."""
import argparse
import hashlib
import json
from collections import Counter,defaultdict
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN,center,contained,iou,valid_rect
from verification.doclaynet_characters.runner import compact,summarize
from verification.doclaynet_context.runner import map_box,accumulate
from verification.doclaynet_order.runner import CLASSES,candidate_summary,inspect as previous_inspect

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d9/bag_plan.json"


def signature(bag):
    return tuple(sorted(bag.items()))


def inventory(raw):
    glyphs={}
    lines=[]
    blocks=[]
    for b,block in enumerate(raw["blocks"]):
        if not block.get("lines"):
            continue
        block_ids=set()
        for l,line in enumerate(block["lines"]):
            ids=set()
            for s,span in enumerate(line["spans"]):
                for c,ch in enumerate(span["chars"]):
                    text=compact(ch["c"])
                    if not text:
                        continue
                    key=(b,l,s,c)
                    glyphs[key]=(Counter(text),ch["bbox"])
                    ids.add(key)
            if ids:
                lines.append(frozenset(ids))
                block_ids.update(ids)
        if block_ids:
            blocks.append(frozenset(block_ids))
    return glyphs,lines,blocks


def bag_of(ids,glyphs):
    bag=Counter()
    for key in ids:
        bag.update(glyphs[key][0])
    return bag


def native_candidates(glyphs,lines,blocks,wanted):
    by_signature=defaultdict(set)
    memberships=set(lines)
    for i in range(len(blocks)):
        ids=set()
        for block in blocks[i:i+3]:
            ids.update(block)
            memberships.add(frozenset(ids))
    for ids in memberships:
        sig=signature(bag_of(ids,glyphs))
        if sig in wanted:
            by_signature[sig].add(ids)
    return by_signature


def source_bags(groups):
    return [Counter("".join(compact(c["text"]) for c in group)) for group in groups]


def text_correspondence(bags,candidates):
    freq=Counter(signature(b) for b in bags if b)
    owners=defaultdict(set)
    proposals={}
    for i,bag in enumerate(bags):
        if not bag:
            continue
        options=candidates.get(signature(bag),set())
        proposals[i]=options
        for option in options:
            for glyph in option:
                owners[glyph].add(i)
    result={}
    for i,bag in enumerate(bags):
        options=proposals.get(i,set())
        if not bag:
            result[i]=("EMPTY_SOURCE",None)
        elif freq[signature(bag)]!=1:
            result[i]=("DUPLICATE_SOURCE_BAG",None)
        elif not options:
            result[i]=("NO_EXACT_NATIVE_BAG",None)
        elif len(options)!=1:
            result[i]=("AMBIGUOUS_NATIVE_BAG",None)
        else:
            ids=next(iter(options))
            if any(len(owners[g])!=1 for g in ids):
                result[i]=("GLYPH_COLLISION",None)
            else:
                result[i]=("TEXT_ONLY_CANDIDATE",ids)
    return result


def envelope(ids,glyphs):
    boxes=[glyphs[g][1] for g in ids]
    if not boxes or any(not valid_rect(b) for b in boxes):
        return None
    return [min(b[0] for b in boxes),min(b[1] for b in boxes),
            max(b[2] for b in boxes),max(b[3] for b in boxes)]


def composition(source,native):
    return {"source_codepoints":sum(source.values()),"native_codepoints":sum(native.values()),
            "shared_codepoints":sum((source&native).values()),
            "missing_codepoints":sum((source-native).values()),
            "extra_codepoints":sum((native-source).values())}


def region_audit(row,raw,points):
    groups=row["pdf_cells"]
    require(len(groups)==len(row["category_id"])==len(row["bboxes"]),"Region arrays differ")
    glyphs,lines,blocks=inventory(raw)
    bags=source_bags(groups)
    candidates=native_candidates(glyphs,lines,blocks,{signature(b) for b in bags if b})
    matches=text_correspondence(bags,candidates)
    m=row["metadata"]
    canvas=(m["coco_width"],m["coco_height"])
    metrics={k:Counter() for k in ("formula","other")}
    evidence=[]
    page_bag=bag_of(glyphs,glyphs)
    for i,(bag,cat,box) in enumerate(zip(bags,row["category_id"],row["bboxes"])):
        out=metrics["formula" if cat==3 else "other"]
        state,ids=matches[i]
        out["regions"]+=1
        out[state]+=1
        out["source_cells"]+=len(groups[i])
        out["page_missing_codepoints_lower_bound"]+=sum((bag-page_bag).values())
        entry={"region":i,"source_cells":len(groups[i]),"source_codepoints":sum(bag.values()),"status":state}
        region=map_box(box,canvas,points)
        if region is None:
            out["invalid_region_geometry"]+=1
        else:
            inside={g for g,(_,bbox) in glyphs.items() if valid_rect(bbox) and contained(region,center(bbox))}
            comp=composition(bag,bag_of(inside,glyphs))
            entry["geometry_conditioned_composition"]=comp
            if bag:
                out["composition_regions"]+=1
                for k,v in comp.items():
                    out["composition_"+k]+=v
        if ids is not None:
            native=envelope(ids,glyphs)
            if region is None or native is None:
                out["candidate_invalid_geometry"]+=1
            else:
                score=iou(region,native)
                n_inside=sum(contained(region,center(glyphs[g][1])) for g in ids)
                out["candidate_valid_geometry"]+=1
                out["candidate_iou_sum"]+=score
                out["candidate_iou_ge_05"]+=int(score>=.5)
                out["candidate_glyphs"]+=len(ids)
                out["candidate_contained_glyphs"]+=n_inside
                entry["candidate_geometry"]={"iou":score,"glyphs":len(ids),"contained_glyphs":n_inside}
            entry["candidate_glyph_ids"]=[list(g) for g in sorted(ids)]
        evidence.append(entry)
    return {k:dict(v) for k,v in metrics.items()},evidence


def bag_summary(c):
    require(sum(c[k] for k in ("EMPTY_SOURCE","DUPLICATE_SOURCE_BAG","NO_EXACT_NATIVE_BAG",
                              "AMBIGUOUS_NATIVE_BAG","GLYPH_COLLISION","TEXT_ONLY_CANDIDATE","PDF_BLOCKED"))==c["regions"],"Region accounting mismatch")
    require(c["candidate_valid_geometry"]+c["candidate_invalid_geometry"]==c["TEXT_ONLY_CANDIDATE"],"Candidate accounting mismatch")
    require(c["composition_shared_codepoints"]+c["composition_missing_codepoints"]==c["composition_source_codepoints"],"Source composition accounting mismatch")
    require(c["composition_shared_codepoints"]+c["composition_extra_codepoints"]==c["composition_native_codepoints"],"Native composition accounting mismatch")
    def ratio(a,b):
        return c[a]/c[b] if c[b] else None
    return {**c,"candidate_region_rate":ratio("TEXT_ONLY_CANDIDATE","regions"),
            "candidate_mean_iou":ratio("candidate_iou_sum","candidate_valid_geometry"),
            "candidate_glyph_containment":ratio("candidate_contained_glyphs","candidate_glyphs"),
            "geometry_conditioned_source_coverage":ratio("composition_shared_codepoints","composition_source_codepoints"),
            "geometry_conditioned_native_coverage":ratio("composition_shared_codepoints","composition_native_codepoints")}


def inspect(row):
    import pymupdf
    out=previous_inspect(row)
    if out["status"]!="DIAGNOSTIC_ONLY" and out["blocked_causes"]!=["NONZERO_CROP_ORIGIN"]:
        metrics={k:Counter() for k in ("formula","other")}
        for cat,group in zip(row["category_id"],row["pdf_cells"]):
            c=metrics["formula" if cat==3 else "other"]
            c.update(regions=1,PDF_BLOCKED=1,source_cells=len(group))
        out["bag_metrics"]={k:dict(v) for k,v in metrics.items()}
        return out
    with pymupdf.open(stream=row["pdf"],filetype="pdf") as doc:
        page=doc[0]
        raw=page.get_text("rawdict",flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        metrics,evidence=region_audit(row,raw,(page.rect.width,page.rect.height))
    out.update(bag_metrics=metrics,bag_evidence=evidence)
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
