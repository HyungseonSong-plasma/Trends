"""Cross-parser composition diagnostics for frozen training samples."""
import argparse
import hashlib
import json
import logging
import unicodedata
from collections import Counter
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,pdf_audit,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN,center,contained,valid_rect
from verification.doclaynet_characters.runner import block_causes
from verification.doclaynet_context.runner import map_box
from verification.doclaynet_bag.runner import inventory,source_bags,bag_of,composition
from .pdfminer_adapter import extract

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d11/cross_engine_plan.json"


def category_counts(bag):
    result=Counter()
    for char,n in bag.items():
        result[unicodedata.category(char)]+=n
    return dict(result)


def compare(source,a,b):
    da=source-a
    db=source-b
    common=da&db
    recovered=da-common
    b_only=db-common
    result={"source_codepoints":sum(source.values()),"primary_deficit":sum(da.values()),
            "alternative_deficit":sum(db.values()),"common_deficit":sum(common.values()),
            "recovered_by_alternative":sum(recovered.values()),"alternative_only_deficit":sum(b_only.values()),
            "common_categories":category_counts(common),"recovered_categories":category_counts(recovered),
            "alternative_only_categories":category_counts(b_only)}
    require(result["primary_deficit"]==result["common_deficit"]+result["recovered_by_alternative"],"Primary deficit partition")
    require(result["alternative_deficit"]==result["common_deficit"]+result["alternative_only_deficit"],"Alternative deficit partition")
    return result


def alternative_bag(glyphs):
    out=Counter()
    for bag,_ in glyphs:
        out.update(bag)
    return out


def geometry_allowed(prior,alt):
    if prior["status"]!="DIAGNOSTIC_ONLY" or alt["status"]!="TEXT_AVAILABLE":
        return False
    if prior.get("rotation")!=0 or any(abs(v)>=1e-6 for v in prior.get("crop_origin",[])):
        return False
    box=alt.get("page_bbox",[])
    points=prior.get("points",[])
    return (len(box)==4 and len(points)==2 and valid_rect(box)
            and max(abs(box[0]),abs(box[1]))<1e-6
            and max(abs(box[2]-points[0]),abs(box[3]-points[1]))<=1)


def top_left(box,height):
    return [box[0],height-box[3],box[2],height-box[1]]


def primary_data(row):
    import pymupdf
    prior=pdf_audit(row)
    eligible=prior["status"]=="DIAGNOSTIC_ONLY" or block_causes(prior)==["NONZERO_CROP_ORIGIN"]
    if not eligible:
        return prior,None,None
    with pymupdf.open(stream=row["pdf"],filetype="pdf") as doc:
        p=doc[0]
        raw=p.get_text("rawdict",flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        glyphs,_,_=inventory(raw)
        return prior,bag_of(glyphs,glyphs),glyphs


def inspect(row):
    prior,a,primary_glyphs=primary_data(row)
    try:
        alt,glyphs=extract(row["pdf"])
    except Exception as exc:
        # Preserve parse failures, without leaking raw source strings.
        alt={"status":"PARSE_ERROR","error_type":type(exc).__name__}
        glyphs=[]
    b=alternative_bag(glyphs) if alt["status"] in ("TEXT_AVAILABLE","NO_TEXT") else None
    cohort="CROP_DIAGNOSTIC" if block_causes(prior)==["NONZERO_CROP_ORIGIN"] else prior["status"]
    geom=geometry_allowed(prior,alt)
    m=row["metadata"]
    canvas=(m["coco_width"],m["coco_height"])
    records=[]
    for i,(bag,cat,box,group) in enumerate(zip(source_bags(row["pdf_cells"]),row["category_id"],row["bboxes"],row["pdf_cells"])):
        record={"region":i,"category":cat,"cells":len(group),"source_codepoints":sum(bag.values()),
                "pdf_cohort":cohort,"primary_status":prior["status"],"alternative_status":alt["status"],
                "primary_deficit":None if a is None else sum((bag-a).values()),
                "alternative_deficit":None if b is None else sum((bag-b).values()),
                "comparison":compare(bag,a,b) if a is not None and b is not None else None,
                "geometry_composition":None,"reference_status":"NOT_ADOPTED"}
        if geom and a is not None:
            region=map_box(box,canvas,prior["points"])
            if region is not None:
                inside_a={k for k,(_,r) in primary_glyphs.items() if valid_rect(r) and contained(region,center(r))}
                inside_b=Counter()
                for chars,r in glyphs:
                    if valid_rect(r):
                        rr=top_left(r,alt["page_bbox"][3])
                        if contained(region,center(rr)):
                            inside_b.update(chars)
                record["geometry_composition"]={"primary":composition(bag,bag_of(inside_a,primary_glyphs)),
                                                "alternative":composition(bag,inside_b)}
        records.append(record)
    return {"primary":prior,"alternative":alt,"geometry_eligible":geom,"regions":records}


def aggregate(records):
    totals={}
    for r in records:
        key=r["role"]+":"+r["pdf_cohort"]+":"+("formula" if r["category"]==3 else "other")
        c=totals.setdefault(key,Counter())
        c["regions"]+=1
        c["cells"]+=r["cells"]
        c["source_codepoints"]+=r["source_codepoints"]
        c["alt_status:"+r["alternative_status"]]+=1
        if r["primary_deficit"] is not None:
            c["primary_evaluated_regions"]+=1
            c["primary_deficit"]+=r["primary_deficit"]
        if r["alternative_deficit"] is not None:
            c["alternative_evaluated_regions"]+=1
            c["alternative_deficit"]+=r["alternative_deficit"]
        if r["comparison"] is not None:
            c["paired_regions"]+=1
            d=r["comparison"]
            for name in ("source_codepoints","primary_deficit","alternative_deficit","common_deficit","recovered_by_alternative","alternative_only_deficit"):
                c["paired_"+name]+=d[name]
            for name in ("common_categories","recovered_categories","alternative_only_categories"):
                for cat,n in d[name].items():
                    c[name+":"+cat]+=n
        if r["geometry_composition"] is not None:
            c["geometry_regions"]+=1
            for engine,comp in r["geometry_composition"].items():
                for name,n in comp.items():
                    c["geometry_"+engine+"_"+name]+=n
    for c in totals.values():
        require(c["paired_primary_deficit"]==c["paired_common_deficit"]+c["paired_recovered_by_alternative"],"Primary aggregate partition")
        require(c["paired_alternative_deficit"]==c["paired_common_deficit"]+c["paired_alternative_only_deficit"],"Alternative aggregate partition")
        require(sum(v for k,v in c.items() if k.startswith("alt_status:"))==c["regions"],"Alternative status accounting")
    return {k:dict(v) for k,v in totals.items()}


def run(root):
    import pyarrow.parquet as pq
    from importlib.metadata import version
    require(version("pdfminer.six")=="20260107","Alternative parser version mismatch")
    logging.getLogger("pdfminer").setLevel(logging.CRITICAL)
    plan=json.loads(PLAN.read_text())
    prev=json.loads(SHARD_PLAN.read_text())
    root.mkdir(parents=True,exist_ok=False)
    samples=[]
    records=[]
    counts=Counter()
    statuses=Counter()
    alternative_status=Counter()
    seen=set()
    shards=[]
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
                statuses[entry["primary"]["status"]]+=1
                alternative_status[entry["alternative"]["status"]]+=1
                for r in entry.pop("regions"):
                    identity=[spec["path"],idx,m["page_hash"],r["region"]]
                    r.update(shard=spec["path"],row=idx,page_hash=m["page_hash"],role=target,
                             region_id=hashlib.sha256(json.dumps(identity,separators=(",",":")).encode()).hexdigest())
                    records.append(r)
                samples.append({"shard":spec["path"],"row":idx,"role":target,**entry})
        require(invalid==spec["expected_invalid_rows"],"Prior invalid row count changed")
        shards.append({"path":spec["path"],"sha256":spec["sha256"],"bytes_verified":size,"invalid_rows":invalid})
        path.unlink()
    require(counts=={"positive":30,"negative":30},"Prior sample count changed")
    require(statuses=={"DIAGNOSTIC_ONLY":93,"BLOCKED":7},"Prior PDF status changed")
    require(len(records)==945 and len({r["region_id"] for r in records})==945,"Prior region count/identity uniqueness")
    summary=aggregate(records)
    f=summary["positive:DIAGNOSTIC_ONLY:formula"]
    require(f["regions"]==84 and f["cells"]==3056 and f["primary_deficit"]==2656,"Primary formula replay changed")
    return {"revision":plan["revision"],"plan_sha256":hashlib.sha256(PLAN.read_bytes()).hexdigest(),
            "engine_versions":{"pymupdf":version("PyMuPDF"),"pdfminer.six":version("pdfminer.six")},
            "shards":shards,"samples":samples,"region_records":records,"summary":summary,
            "primary_status":dict(statuses),"alternative_status":dict(alternative_status),
            "prior_replay":"PASS_COUNTS_ONLY","adoption":"BLOCKED","detector_evaluation":"NOT_EVALUATED",
            "holdout":"NOT_EVALUATED","independent_review":"PENDING","rights":"PENDING","default_changed":False,
            "limitations":["Independent parser implementation, not independent gold.",
                           "Character bags do not establish glyph correspondence or semantic equivalence.",
                           "CID placeholders excluded from alternative counts, recorded separately.",
                           "Geometry comparison excludes crop-origin and unsupported pages; conditioned on annotation.",
                           "No archived per-page identity comparison; transitive dependency versions not frozen."]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    report=run(a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in report.items() if k not in ("samples","region_records")},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
