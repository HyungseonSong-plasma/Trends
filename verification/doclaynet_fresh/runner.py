"""Inventory all training shards, freeze a fresh document-group cohort, then evaluate fixed proposals."""
import argparse
import json
import unicodedata
from collections import Counter,defaultdict,deque
from pathlib import Path,PurePosixPath

from verification.doclaynet_audit.runner import inventory,resolve,rows,require,bounds_diagnostics,pdf_audit
from .transport import Transport,PacedRangeReader,verified_download
from .checkpoint import checkpoint_entry,persist,restore,status as checkpoint_status
from verification.doclaynet_reference.runner import canonical,digest,page_id
from verification.doclaynet_localization.runner import PLAN as LOCAL_PLAN,load_archive
from verification.doclaynet_review_packet.runner import normalized_box
from verification.doclaynet_detector.runner import source_page,candidates
from verification.doclaynet_additive.runner import replay_features
from verification.doclaynet_bands.runner import new_candidates,evaluate
from verification.doclaynet_integrated.runner import combine

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d21/fresh_plan.json"


def document_key(filename):
    if not isinstance(filename,str) or not filename.strip():
        return None
    name=unicodedata.normalize("NFKC",filename).replace("\\","/").strip().casefold()
    name=PurePosixPath(name).name
    return digest(name.encode()) if name not in ("",".","..") else None


def metadata_record(spec,index,row):
    m=row["metadata"]
    h=m.get("page_hash")
    doc=document_key(m.get("original_filename"))
    number=m.get("page_no")
    cats=row["category_id"]
    require(isinstance(cats,list) and all(type(c) is int and 1<=c<=11 for c in cats),"Invalid source category array")
    return {"shard":spec["path"],"row":index,"page_hash":h if isinstance(h,str) and h else None,
            "document_key":doc,"page_no":number if type(number) is int and number>=0 else None,
            "document_category":m.get("doc_category"),"formula_regions":cats.count(3),
            "role":"positive" if 3 in cats else "negative"}


def eligibility(records,excluded_shards):
    hashes=Counter(r["page_hash"] for r in records if r["page_hash"])
    locators=Counter((r["document_key"],r["page_no"]) for r in records if r["document_key"] and r["page_no"] is not None)
    old=[r for r in records if r["shard"] in excluded_shards]
    old_hashes={r["page_hash"] for r in old if r["page_hash"]}
    old_docs={r["document_key"] for r in old if r["document_key"]}
    eligible=[]
    rejected=Counter()
    for r in records:
        if r["document_category"]!="scientific_articles":
            rejected["NON_SCIENTIFIC"]+=1
            continue
        h,doc,n=r["page_hash"],r["document_key"],r["page_no"]
        if not h or not doc or n is None:
            why="MISSING_IDENTITY"
        elif r["shard"] in excluded_shards:
            why="PRIOR_SHARD"
        elif h in old_hashes or doc in old_docs:
            why="PRIOR_PAGE_OR_DOCUMENT"
        elif hashes[h]!=1:
            why="DUPLICATE_PAGE_HASH"
        elif locators[(doc,n)]!=1:
            why="DUPLICATE_DOCUMENT_PAGE"
        else:
            eligible.append(r)
            continue
        rejected[why]+=1
    require(len(eligible)+sum(rejected.values())==len(records),"Inventory accounting mismatch")
    return eligible,rejected,old_docs,old_hashes


def select(eligible,specs,policy):
    eligible_shards={r["shard"] for r in eligible}
    chosen=[s["path"] for s in specs if s["path"] in eligible_shards and s["bytes"]<=policy["max_shard_bytes"]][:policy["max_shards"]]
    groups=defaultdict(deque)
    for r in sorted(eligible,key=lambda r:(r["shard"],r["row"])):
        if r["shard"] in chosen:
            groups[r["document_key"]].append(r)
    counts=Counter()
    doc_counts=Counter()
    selected=[]
    while True:
        changed=False
        for doc in sorted(groups):
            queue=groups[doc]
            if doc_counts[doc]>=policy["max_pages_per_document"]:
                continue
            while queue:
                r=queue.popleft()
                if counts[r["role"]]>=policy["target_each"]:
                    continue
                selected.append(r)
                counts[r["role"]]+=1
                doc_counts[doc]+=1
                changed=True
                break
        if not changed or all(counts[r]>=policy["target_each"] for r in ("positive","negative")):
            break
    return selected,chosen,counts


def scan(plan,checkpoint_root,transport,resume=None):
    import pyarrow.parquet as pq
    specs=transport.call(lambda:inventory(plan["source"]))
    budget=[plan["inventory"]["range_budget_bytes"]]
    checkpoint_root.mkdir(parents=True,exist_ok=False)
    plan_sha=digest(PLAN.read_bytes())
    restored,entries=[],[]
    checkpoint_status(checkpoint_root,plan["source"],plan_sha,entries)
    if resume is not None:
        restored,entries=restore(*resume,specs,plan["source"],plan_sha,budget,checkpoint_root)
    records=[]
    scans=[]
    for i,spec in enumerate(specs):
        if i<len(restored):
            current=restored[i]["records"]
            resumed=True
        else:
            before=budget[0]
            with PacedRangeReader(resolve(plan["source"],spec),spec["bytes"],budget,transport) as stream:
                parquet=pq.ParquetFile(stream)
                current=[metadata_record(spec,j,r) for j,r in enumerate(rows(parquet,plan["inventory"]["columns"]))]
                require(len(current)==parquet.metadata.num_rows,"Metadata row count mismatch")
            persist(checkpoint_root,i,checkpoint_entry(spec,current,before-budget[0]),entries,plan["source"],plan_sha)
            resumed=False
        records.extend(current)
        counts=Counter(r["document_category"] for r in current)
        scans.append({**spec,"rows":len(current),"categories":dict(counts)})
        print(json.dumps({"scanned_shards":len(scans),"path":spec["path"],"rows":len(current),"resumed":resumed},sort_keys=True),flush=True)
    checkpoint_status(checkpoint_root,plan["source"],plan_sha,entries,complete=True)
    require(len(scans)==72,"Incomplete training inventory")
    policy=plan["selection"]
    excluded={specs[i]["path"] for i in policy["excluded_shard_indices"]}
    eligible,rejected,old_docs,old_hashes=eligibility(records,excluded)
    roster,chosen,counts=select(eligible,specs,policy)
    require(not any(r["document_key"] in old_docs or r["page_hash"] in old_hashes for r in roster),"Prior source leakage")
    require(len({r["page_hash"] for r in roster})==len(roster),"Duplicate selected page")
    report={"upstream_revision":plan["source"]["revision"],"shards":scans,"scan_complete":True,
            "range_bytes_read":plan["inventory"]["range_budget_bytes"]-budget[0],"metadata_rows":len(records),
            "metadata_document_groups":len({r["document_key"] for r in records if r["document_key"]}),
            "scientific_eligible_rows":len(eligible),"excluded_counts":dict(rejected),
            "prior_document_groups_excluded":len(old_docs),"prior_page_hashes_excluded":len(old_hashes),
            "selected_shards":chosen,"selected_counts":dict(counts),
            "selected_document_groups":len({r["document_key"] for r in roster}),
            "selection_complete":all(counts[r]==policy["target_each"] for r in ("positive","negative")),
            "roster":roster,"full_inventory_sha256":digest(canonical(records))}
    return report,specs,records


def source_regions(row,record):
    canvas=[row["metadata"]["coco_width"],row["metadata"]["coco_height"]]
    return [{"region_id":digest(canonical([record["shard"],record["row"],record["page_hash"],i])),
             "bbox_1000":normalized_box(box,canvas)}
            for i,(cat,box) in enumerate(zip(row["category_id"],row["bboxes"],strict=True)) if cat==3]


def acquire(plan,report,specs,root,prior_digests,transport):
    import pyarrow.parquet as pq
    wanted={(r["shard"],r["row"]):r for r in report["roster"]}
    seen=set()
    selected=[]
    pins=[]
    for spec in specs:
        if spec["path"] not in {r["shard"] for r in wanted.values()}:
            continue
        path=root/Path(spec["path"]).name
        require(spec["bytes"]<=plan["selection"]["max_shard_bytes"],"Shard size limit")
        count=verified_download(transport,resolve(plan["source"],spec),path,spec["sha256"],spec["bytes"])
        require(count==spec["bytes"],"Full shard byte count mismatch")
        pins.append({**spec,"bytes_verified":count})
        for idx,row in enumerate(rows(pq.ParquetFile(path),["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            key=(spec["path"],idx)
            if key not in wanted:
                continue
            require(key not in seen,"Duplicate source replay")
            seen.add(key)
            record=wanted[key]
            require(metadata_record(spec,idx,row)==record,"Metadata replay mismatch")
            pid=page_id(*key,record["page_hash"])
            out={**record,"page_id":pid,"pdf_sha256":None,"status":"BLOCKED","reasons":[]}
            raw=row["pdf"]
            if not isinstance(raw,bytes) or not raw:
                out["reasons"].append("MISSING_PDF")
            else:
                out["pdf_sha256"]=digest(raw)
                if out["pdf_sha256"] in prior_digests:
                    out["reasons"].append("PRIOR_DEVELOPMENT_PDF_DIGEST")
            problems=bounds_diagnostics(row)
            if problems:
                out["reasons"].append("SOURCE_BOUNDS_INVALID")
                out["bounds_issues"]=problems
            if not out["reasons"]:
                audit=pdf_audit(row)
                if audit["status"]!="DIAGNOSTIC_ONLY":
                    out["reasons"].append("PDF_FEASIBILITY")
                    out["pdf_diagnostic"]=audit.get("reason","UNKNOWN")
                else:
                    out["pdf_points"]=audit["points"]
                    out["regions"]=source_regions(row,record)
                    require(len(out["regions"])==record["formula_regions"],"Region count drift")
                    (root/(pid+".pdf")).write_bytes(raw)
            selected.append(out)
        path.unlink()
    require(seen==set(wanted),"Selected roster replay incomplete")
    duplicates=Counter(r["pdf_sha256"] for r in selected if r["pdf_sha256"])
    for r in selected:
        if r["pdf_sha256"] and duplicates[r["pdf_sha256"]]>1:
            r["reasons"].append("DUPLICATE_SELECTED_PDF_DIGEST")
        if not r["reasons"]:
            r["status"]="ELIGIBLE"
    return selected,pins


def evaluate_page(page,refs,controls):
    qs=candidates(page,controls["D4"])
    fs,_=replay_features(page,qs,controls["D4"])
    existing={canonical([q["bbox_1000"],sorted(q["glyph_refs"])]) for q in qs}
    bands=new_candidates(page,controls["band"],existing)
    fused=combine(qs,fs,controls["D4"],controls["additive"],bands)
    stages={"D3":qs,"D4":[q for q in fused if q["channel"]=="D4"],"INTEGRATED":fused}
    out={}
    for stage,items in stages.items():
        r,_=evaluate(refs,items)
        out[stage]={**r,"matched_ids":sorted(r["matched_ids"])}
    require(out["D4"]["candidates"]<=out["INTEGRATED"]["candidates"],"Baseline proposal removed")
    d4=set(out["D4"]["matched_ids"])
    integrated=set(out["INTEGRATED"]["matched_ids"])
    return {"stages":out,"channel_counts":dict(Counter(q["channel"] for q in fused)),
            "lost_D4_matched_ids":sorted(d4-integrated),"gained_D4_matched_ids":sorted(integrated-d4)}


def run(prior_archive,source_archive,root,out,checkpoint_root,resume=None):
    plan=json.loads(PLAN.read_text())
    prior=load_archive(prior_archive,plan["prior"])
    local=json.loads(LOCAL_PLAN.read_text())
    source=load_archive(source_archive,local["artifacts"]["source"])
    require(prior["development_target"]=="MET" and prior["adoption"]==source["adoption"]=="BLOCKED","Unexpected baseline status")
    require(prior["selected_screening"]==plan["controls"]["additive"] and prior["selected_band"]==plan["controls"]["band"],"Frozen profile drift")
    frozen=json.loads((PLAN.parents[1]/"rev04e05z_r1d14/detector_plan.json").read_text())
    require(frozen["controls"]["D4"]==plan["controls"]["D4"],"Frozen D4 drift")
    prior_digests={p["source"]["pdf_sha256"] for p in source["pages"]}
    require(len(prior_digests)==60,"Prior PDF roster drift")
    root.mkdir(parents=True,exist_ok=False)
    out.mkdir(parents=True,exist_ok=False)
    transport=Transport()
    inv,specs,records=scan(plan,checkpoint_root,transport,resume)
    (out/"training-metadata-inventory.json").write_bytes(canonical(records))
    require(digest((out/"training-metadata-inventory.json").read_bytes())==inv["full_inventory_sha256"],"Inventory persistence mismatch")
    del records
    roster_digest=digest(canonical(inv["roster"]))
    (out/"inventory-and-frozen-roster.json").write_text(json.dumps({**inv,"roster_sha256":roster_digest},sort_keys=True,allow_nan=False)+"\n")
    print(json.dumps({"metadata_rows":inv["metadata_rows"],"scientific_eligible_rows":inv["scientific_eligible_rows"],
                      "selected_counts":inv["selected_counts"],"selected_document_groups":inv["selected_document_groups"],
                      "roster_sha256":roster_digest},sort_keys=True),flush=True)
    pages,pins=acquire(plan,inv,specs,root,prior_digests,transport)
    totals=defaultdict(Counter)
    roles=defaultdict(lambda:defaultdict(Counter))
    documents=defaultdict(lambda:defaultdict(Counter))
    channels=Counter()
    lost=[]
    gained=[]
    for p in pages:
        path=root/(p["page_id"]+".pdf")
        if p["status"]=="ELIGIBLE":
            try:
                native=source_page(path,p["page_id"])
            except (ValueError,RuntimeError) as exc:
                p["status"]="BLOCKED"
                p["reasons"].append("NATIVE_SOURCE_PIPELINE_"+type(exc).__name__)
            else:
                require(max(abs(a-b) for a,b in zip([native.width,native.height],p["pdf_points"],strict=True))<1e-6,"Native coordinate frame drift")
                result=evaluate_page(native,p["regions"],plan["controls"])
                p.update(result)
                p["status"]="EVALUATED"
                for stage,r in result["stages"].items():
                    counts={k:r[k] for k in ("candidates","covered","matched")}
                    counts["annotations"]=p["formula_regions"]
                    counts["pages"]=1
                    totals[stage].update(counts)
                    roles[p["role"]][stage].update(counts)
                    documents[p["document_key"]][stage].update(counts)
                channels.update(result["channel_counts"])
                lost.extend(result["lost_D4_matched_ids"])
                gained.extend(result["gained_D4_matched_ids"])
        if path.exists():
            path.unlink()
        print(json.dumps({"processed_pages":p["page_id"],"status":p["status"]}),flush=True)
    require(len(pages)==len(inv["roster"]) and all(p["status"] in ("BLOCKED","EVALUATED") for p in pages),"Page accounting mismatch")
    status=Counter(p["status"] for p in pages)
    reasons=Counter(reason for p in pages for reason in p["reasons"])
    evaluated=sum(p["formula_regions"] for p in pages if p["status"]=="EVALUATED")
    selected=sum(p["formula_regions"] for p in pages)
    for stage,t in totals.items():
        require(t["annotations"]==evaluated and t["pages"]==status["EVALUATED"],"Evaluation denominator mismatch")
    require(sum(channels.values())==totals["INTEGRATED"]["candidates"],"Channel count mismatch")
    report={"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"roster_sha256":roster_digest,
            "scope":"FRESH_TRAINING_DRAFT_DIAGNOSTIC","inventory_summary":{k:v for k,v in inv.items() if k not in ("shards","roster")},
            "full_verified_shards":pins,"selected_pages":len(pages),"page_status":dict(status),"blocked_reasons":dict(reasons),
            "selected_annotations":selected,"evaluated_annotations":evaluated,"blocked_annotations":selected-evaluated,
            "totals":totals,"by_annotation_role":roles,"by_document":documents,"channel_counts":dict(channels),
            "lost_D4_matched_ids":lost,"gained_D4_matched_ids":gained,"pages":pages,
            "generalization_status":"DIAGNOSTIC_ONLY" if status["EVALUATED"] else "NO_EVALUABLE_PAGES",
            "geometry_reference":"BLOCKED","semantic_reference":"BLOCKED","adoption":"BLOCKED","rights":"PENDING",
            "independent_review":"PENDING","detector_evaluation":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "rule_tuning":False,"default_changed":False,"limitations":[plan["limits"],"Blocked pages remain in selected denominator. Selection is deterministic but not representative random sampling."]}
    (out/"fresh-corpus-diagnostic.json").write_text(json.dumps(report,sort_keys=True,allow_nan=False)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k not in ("pages","by_document")},sort_keys=True,allow_nan=False))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("prior_archive","source_archive","temporary_root"):
        p.add_argument(name,type=Path)
    p.add_argument("--output-dir",type=Path,required=True)
    p.add_argument("--checkpoint-dir",type=Path,required=True)
    p.add_argument("--resume-checkpoint",type=Path)
    p.add_argument("--resume-sha256")
    a=p.parse_args()
    require(bool(a.resume_checkpoint)==bool(a.resume_sha256),"Resume archive and SHA must be supplied together")
    resume=(a.resume_checkpoint,a.resume_sha256) if a.resume_checkpoint else None
    run(a.prior_archive,a.source_archive,a.temporary_root,a.output_dir,a.checkpoint_dir,resume)


if __name__=="__main__":
    main()
