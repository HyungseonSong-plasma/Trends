"""Reconstruct original formula-region geometry for independent local review."""
import argparse
import json
import math
import zipfile
from collections import Counter
from pathlib import Path

from verification.doclaynet_reference.runner import canonical,digest,review_template,page_id
from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,pdf_audit,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d15/review_packet_plan.json"


def read_archive(path,plan):
    spec=plan["reference_artifact"]
    require(digest(path.read_bytes())==spec["sha256"],"Reference archive digest mismatch")
    with zipfile.ZipFile(path) as z:
        def member(name):
            require(z.namelist().count(name)==1,"Missing or duplicate member: "+name)
            require(z.getinfo(name).file_size<50_000_000,"Member too large")
            return json.loads(z.read(name))
        manifest=member("reference-manifest.json")
        template=member("review-template.json")
        gate=member("gate-result.json")
    require(digest(canonical(manifest))==spec["manifest_sha256"],"Manifest digest mismatch")
    require(manifest["adoption"]=="BLOCKED" and manifest["scope"]=="DEVELOPMENT_ONLY","Manifest scope mismatch")
    require(template==review_template(manifest),"Review template is not blank or not bound to manifest")
    require(gate["adoption"]=="BLOCKED" and gate["independent_evidence_verification"]=="NOT_EVALUATED","Unexpected approval")
    require(len(manifest["pages"])==60 and len(manifest["regions"])==84 and len(manifest["quarantined_rows"])==39,"Manifest counts drift")
    return manifest,template


def normalized_box(box,canvas):
    require(len(box)==4 and len(canvas)==2,"Invalid box dimensions")
    require(all(type(v) in (int,float) and math.isfinite(v) for v in [*box,*canvas]),"Nonfinite geometry")
    x,y,w,h=box
    W,H=canvas
    require(W>0 and H>0 and w>0 and h>0,"Degenerate geometry")
    # Same raw-coordinate tolerance as the upstream bounds audit; never clamp.
    require(x>=-1e-6 and y>=-1e-6 and x+w<=W+1e-6 and y+h<=H+1e-6,"Box outside source frame")
    return [1000*x/W,1000*y/H,1000*(x+w)/W,1000*(y+h)/H]


def build_page(row,page,manifest_regions):
    m=row["metadata"]
    require(page["page_id"]==page_id(page["shard"],page["row"],page["page_hash"]),"Page ID mismatch")
    require(m["page_hash"]==page["page_hash"] and m["doc_category"]=="scientific_articles","Source page mismatch")
    require(digest(row["pdf"])==page["pdf_sha256"],"PDF digest mismatch")
    require(not bounds_diagnostics(row),"Invalid source bounds")
    audit=pdf_audit(row)
    require(audit["status"]=="DIAGNOSTIC_ONLY" and audit["rotation"]==0,"Unsupported PDF frame")
    canvas=[m["coco_width"],m["coco_height"]]
    boxes=[]
    for i,(cat,box) in enumerate(zip(row["category_id"],row["bboxes"],strict=True)):
        if cat!=3:
            continue
        rid=digest(json.dumps([page["shard"],page["row"],page["page_hash"],i],separators=(",",":")).encode())
        require(rid in manifest_regions,"Unknown source region ID")
        r=manifest_regions[rid]
        require(r["page_id"]==page["page_id"] and r["region_index"]==i and r["category"]==3,"Region identity mismatch")
        boxes.append({"region_id":rid,"region_index":i,"source_xywh":box,"bbox_1000":normalized_box(box,canvas),
                      "geometry":"NOT_EVALUATED"})
    require([b["region_id"] for b in boxes]==page["formula_region_ids"],"Formula roster mismatch")
    require(bool(boxes)==(page["role"]=="positive"),"Formula annotation role mismatch")
    return {"page_id":page["page_id"],"source":{"shard":page["shard"],"row":page["row"],"page_hash":page["page_hash"],
                                              "pdf_sha256":page["pdf_sha256"]},
            "annotation_role":page["role"],"source_canvas":canvas,"pdf_points":audit["points"],
            "rotation":audit["rotation"],"crop_origin":audit["crop_origin"],
            "formula_regions":boxes,"full_page_completeness":"NOT_EVALUATED","source_identity":"NOT_EVALUATED"}


def run(archive,root):
    import pyarrow.parquet as pq
    plan=json.loads(PLAN.read_text())
    source=json.loads(SHARD_PLAN.read_text())
    manifest,template=read_archive(archive,plan)
    wanted={(p["shard"],p["row"]):p for p in manifest["pages"]}
    regions={r["region_id"]:r for r in manifest["regions"]}
    require(len(wanted)==60 and len(regions)==84,"Duplicate source or region ID")
    require(not set(wanted)&{(q["shard"],q["row"]) for q in manifest["quarantined_rows"]},"Quarantined source selected")
    root.mkdir(parents=True,exist_ok=False)
    pages=[]
    seen=set()
    pins=[]
    for spec in source["shards"]:
        path=spec["path"]
        require(path.startswith("data/train-"),"Nontraining source forbidden")
        local=root/Path(path).name
        size=download(resolve(source["source"],spec),local,spec["sha256"],spec["bytes"])
        require(size==spec["bytes"],"Shard bytes mismatch")
        pins.append({"path":path,"sha256":spec["sha256"],"bytes":size})
        for idx,row in enumerate(rows(pq.ParquetFile(local),["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            key=(path,idx)
            if key not in wanted:
                continue
            require(key not in seen,"Duplicate source row")
            seen.add(key)
            pages.append(build_page(row,wanted[key],regions))
        local.unlink()
    require(seen==set(wanted),"Incomplete source roster")
    require(Counter(p["annotation_role"] for p in pages)=={"positive":30,"negative":30},"Page role drift")
    all_ids=[r["region_id"] for p in pages for r in p["formula_regions"]]
    require(len(all_ids)==84 and set(all_ids)==set(regions),"Incomplete formula roster")
    packet={"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"scope":"SOURCE_ONLY_DEVELOPMENT_REVIEW",
            "reference_manifest_sha256":plan["reference_artifact"]["manifest_sha256"],
            "source_pins":pins,"pages":pages,"quarantined_rows":manifest["quarantined_rows"],
            "coordinate_frame":"COCO source XYWH preserved; bbox_1000 is visible-page top-left XYXY, no clipping",
            "review_protocol":["Verify exact PDF SHA256; inspect full unmarked page before the source-region overlay.",
                               "Independently identify all target formula regions; record missing and spurious annotations.",
                               "Confirm absence of target formula regions on negative pages rather than assuming completeness.",
                               "Record independent review evidence and scope using the manifest-bound review template.",
                               "Do not use detector outputs for this review. Original document rights must be verified separately."],
            "source_geometry_review":"NOT_EVALUATED","semantic_reference":"BLOCKED","geometry_reference":"BLOCKED",
            "independent_review":"PENDING","rights":"PENDING","adoption":"BLOCKED","detector_evaluation":"NOT_EVALUATED",
            "final_holdout":"NOT_EVALUATED","default_changed":False}
    return packet,template


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output-dir",type=Path,required=True)
    a=p.parse_args()
    packet,template=run(a.archive,a.temporary_root)
    a.output_dir.mkdir(parents=True,exist_ok=False)
    for name,obj in (("source-review-packet.json",packet),("review-template.json",template)):
        (a.output_dir/name).write_text(json.dumps(obj,sort_keys=True,indent=2,allow_nan=False)+"\n")
    print(json.dumps({"revision":packet["revision"],"packet_sha256":digest(canonical(packet)),
                      "pages":len(packet["pages"]),"formula_regions":sum(len(p["formula_regions"]) for p in packet["pages"]),
                      "quarantined_rows":len(packet["quarantined_rows"]),"adoption":packet["adoption"],
                      "independent_review":packet["independent_review"],"rights":packet["rights"]},sort_keys=True))


if __name__=="__main__":
    main()
