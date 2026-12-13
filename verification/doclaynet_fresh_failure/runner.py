"""Replay only fresh failure pages, preserving the entire frozen cohort accounting."""
import argparse
import json
import zipfile
from collections import Counter,defaultdict
from pathlib import Path

from verification.doclaynet_audit.runner import require,resolve,rows,bounds_diagnostics,pdf_audit
from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_reference.runner import canonical,digest,page_id
from verification.doclaynet_fresh.runner import PLAN as FRESH_PLAN,eligibility,select,metadata_record,source_regions,evaluate_page
from verification.doclaynet_detector.runner import source_page,candidates
from verification.doclaynet_additive.runner import replay_features
from verification.doclaynet_bands.runner import new_candidates,evaluate
from verification.doclaynet_integrated.runner import combine
from verification.doclaynet_screening_audit.runner import failed_predicates,geometry_detail,signature
from verification.reference_localization import iou

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d22/failure_plan.json"
STAGES=("D3","D4","INTEGRATED")


def read_evidence(archive,pin):
    require(digest(archive.read_bytes())==pin["sha256"],"Fresh archive digest mismatch")
    names=("training-metadata-inventory.json","inventory-and-frozen-roster.json","fresh-corpus-diagnostic.json")
    with zipfile.ZipFile(archive) as z:
        require(sorted(z.namelist())==sorted(names),"Fresh archive member roster mismatch")
        for name in names:
            require(z.getinfo(name).file_size<200_000_000,"Evidence member too large")
        data=z.read(names[0])
        records=json.loads(data)
        inv=json.loads(z.read(names[1]))
        report=json.loads(z.read(names[2]))
    require(digest(data)==inv["full_inventory_sha256"] and data==canonical(records),"Inventory canonical digest mismatch")
    return records,inv,report


def validate_inventory(records,inv,plan):
    specs=inv["shards"]
    require(inv["scan_complete"] is True and len(specs)==plan["source"]["train_shards"]==72,"Incomplete inventory")
    require(inv["upstream_revision"]==plan["source"]["revision"],"Source revision drift")
    require(len(records)==inv["metadata_rows"]==sum(s["rows"] for s in specs),"Inventory row count mismatch")
    offset=0
    for i,s in enumerate(specs):
        require(s["path"]==f"data/train-{i:05d}-of-00072.parquet","Shard order mismatch")
        segment=records[offset:offset+s["rows"]]
        require(all(r["shard"]==s["path"] and r["row"]==j for j,r in enumerate(segment)),"Inventory row order mismatch")
        require(dict(Counter(r["document_category"] for r in segment))==s["categories"],"Category counts drift")
        offset+=s["rows"]
    policy=plan["selection"]
    excluded={specs[i]["path"] for i in policy["excluded_shard_indices"]}
    eligible,rejected,old_docs,old_hashes=eligibility(records,excluded)
    roster,chosen,counts=select(eligible,specs,policy)
    require(roster==inv["roster"] and digest(canonical(roster))==inv["roster_sha256"],"Frozen roster replay mismatch")
    require(chosen==inv["selected_shards"] and dict(counts)==inv["selected_counts"],"Selection policy drift")
    require(dict(rejected)==inv["excluded_counts"] and len(eligible)==inv["scientific_eligible_rows"],"Eligibility accounting mismatch")
    require(len(old_docs)==inv["prior_document_groups_excluded"] and len(old_hashes)==inv["prior_page_hashes_excluded"],"Prior exclusion drift")
    require(len({r["document_key"] for r in roster})==inv["selected_document_groups"],"Document group count mismatch")
    return roster


def validate_report(roster,inv,report,plan):
    require(report["revision"]==plan["revision"] and report["plan_sha256"]==digest(FRESH_PLAN.read_bytes()),"Fresh plan drift")
    require(report["scope"]=="FRESH_TRAINING_DRAFT_DIAGNOSTIC" and report["adoption"]=="BLOCKED" and report["rule_tuning"] is False and report["default_changed"] is False,"Unexpected fresh adoption")
    require(report["roster_sha256"]==inv["roster_sha256"],"Report roster mismatch")
    require(report["inventory_summary"]=={k:v for k,v in inv.items() if k not in ("shards","roster","roster_sha256")},"Inventory summary drift")
    wanted={(r["shard"],r["row"]):r for r in roster}
    pages=report["pages"]
    require(len(wanted)==len(pages)==report["selected_pages"],"Selected page count drift")
    seen=set()
    ids=set()
    status=Counter()
    reasons=Counter()
    totals=defaultdict(Counter)
    roles=defaultdict(lambda:defaultdict(Counter))
    documents=defaultdict(lambda:defaultdict(Counter))
    channels=Counter()
    lost=[]
    gained=[]
    targets=[]
    blocked_annotations=0
    for p in pages:
        key=(p["shard"],p["row"])
        require(key in wanted and key not in seen,"Duplicate or unknown report row")
        seen.add(key)
        r=wanted[key]
        require(all(p[k]==v for k,v in r.items()),"Report page metadata drift")
        require(p["page_id"]==page_id(*key,r["page_hash"]),"Page identity drift")
        status[p["status"]]+=1
        reasons.update(p["reasons"])
        if p["status"]=="BLOCKED":
            require(bool(p["reasons"]) and "stages" not in p,"Blocked page counted as evaluated")
            blocked_annotations+=r["formula_regions"]
            continue
        require(p["status"]=="EVALUATED" and not p["reasons"],"Invalid page status")
        refs={q["region_id"] for q in p["regions"]}
        require(len(refs)==len(p["regions"])==r["formula_regions"] and not refs&ids,"Region identity drift")
        ids.update(refs)
        require(set(p["stages"])==set(STAGES),"Stage roster drift")
        for stage,t in p["stages"].items():
            matched=set(t["matched_ids"])
            require(len(matched)==len(t["matched_ids"])==t["matched"] and matched<=refs,"Stage match identity drift")
            require(0<=t["matched"]<=t["covered"]<=len(refs) and t["candidates"]>=t["matched"],"Stage count invariant failed")
            count={k:t[k] for k in ("candidates","covered","matched")}
            count.update(annotations=len(refs),pages=1)
            totals[stage].update(count)
            roles[p["role"]][stage].update(count)
            documents[p["document_key"]][stage].update(count)
        d4=set(p["stages"]["D4"]["matched_ids"])
        fused=set(p["stages"]["INTEGRATED"]["matched_ids"])
        require(p["lost_D4_matched_ids"]==sorted(d4-fused) and p["gained_D4_matched_ids"]==sorted(fused-d4),"Match delta mismatch")
        require(sum(p["channel_counts"].values())==p["stages"]["INTEGRATED"]["candidates"],"Channel count mismatch")
        channels.update(p["channel_counts"])
        lost.extend(p["lost_D4_matched_ids"])
        gained.extend(p["gained_D4_matched_ids"])
        if refs-fused or d4-fused:
            targets.append(p)
    require(seen==set(wanted),"Incomplete page roster")
    require(dict(status)==report["page_status"] and dict(reasons)==report["blocked_reasons"],"Status accounting drift")
    require(dict(totals)==report["totals"] and dict(roles)==report["by_annotation_role"] and dict(documents)==report["by_document"],"Aggregate accounting drift")
    require(dict(channels)==report["channel_counts"] and lost==report["lost_D4_matched_ids"] and gained==report["gained_D4_matched_ids"],"Channel or delta accounting drift")
    require(len(ids)==report["evaluated_annotations"] and blocked_annotations==report["blocked_annotations"] and len(ids)+blocked_annotations==report["selected_annotations"],"Annotation denominator mismatch")
    return targets


def classify(geometry_hits,integrated_hits,matched):
    if matched:
        require(integrated_hits>0,"Matched without threshold candidate")
        return "RETAINED"
    if not geometry_hits:
        return "GENERATION_GEOMETRY_MISS"
    if not integrated_hits:
        return "SCREENING_LOSS"
    return "MATCHING_COMPETITION"


def overlap(ref,qs):
    scores=[iou(ref["bbox_1000"],q["bbox_1000"]) for q in qs]
    best=max(range(len(scores)),key=lambda i:(scores[i],-i),default=None)
    return {"best_iou":scores[best] if best is not None else 0.0,
            "best_candidate_id":qs[best]["candidate_id"] if best is not None else None,
            "threshold_candidates":sum(v>=.5 for v in scores)}


def attribute(page,refs,controls,expected):
    require(evaluate_page(page,refs,controls)==expected,"Fresh per-page result replay mismatch")
    qs=candidates(page,controls["D4"])
    fs,failures=replay_features(page,qs,controls["D4"])
    existing={canonical([q["bbox_1000"],sorted(q["glyph_refs"])]) for q in qs}
    bands=new_candidates(page,controls["band"],existing)
    fused=combine(qs,fs,controls["D4"],controls["additive"],bands)
    channels={"D3":qs,"D4":[q for q in fused if q["channel"]=="D4"],
              "ADDITIVE_SCREENING":[q for q in fused if q["channel"]=="ADDITIVE_SCREENING"],
              "VERTICAL_BAND":bands,"GENERATION_UNION":qs+bands,"INTEGRATED":fused}
    matched=set(expected["stages"]["INTEGRATED"]["matched_ids"])
    details=[]
    for r in refs:
        evidence={name:overlap(r,items) for name,items in channels.items()}
        cause=classify(evidence["GENERATION_UNION"]["threshold_candidates"],evidence["INTEGRATED"]["threshold_candidates"],r["region_id"] in matched)
        record={"region_id":r["region_id"],"diagnostic":cause,"overlap":evidence,
                "lost_D4_match":r["region_id"] in expected["lost_D4_matched_ids"]}
        if cause!="RETAINED":
            hit=[i for i,q in enumerate(qs) if iou(r["bbox_1000"],q["bbox_1000"])>=.5]
            record["threshold_D4_rejections"]=dict(Counter(signature(failures[i]) for i in hit))
            record["threshold_alternative_rejections"]=dict(Counter(signature(failed_predicates(fs[i],controls["additive"])) for i in hit))
            if cause=="GENERATION_GEOMETRY_MISS":
                record["geometry"]=geometry_detail(page,r,qs+bands)
        details.append(record)
    return details


def run(archive,root):
    import pyarrow.parquet as pq
    plan=json.loads(PLAN.read_text())
    pin=json.loads(PLAN.with_name("fresh_pin.json").read_text())
    fresh=json.loads(FRESH_PLAN.read_text())
    records,inv,report=read_evidence(archive,pin)
    roster=validate_inventory(records,inv,fresh)
    targets=validate_report(roster,inv,report,fresh)
    wanted={(p["shard"],p["row"]):p for p in targets}
    pins={s["path"]:s for s in report["full_verified_shards"]}
    specs={s["path"]:s for s in inv["shards"]}
    root.mkdir(parents=True,exist_ok=False)
    seen=set()
    details=[]
    for name in sorted({k[0] for k in wanted}):
        spec=pins[name]
        require(all(spec[k]==specs[name][k] for k in ("path","sha256","bytes")) and spec["bytes_verified"]==spec["bytes"],"Source pin drift")
        path=root/Path(name).name
        require(download(resolve(fresh["source"],spec),path,spec["sha256"],spec["bytes"])==spec["bytes"],"Source byte count mismatch")
        for idx,row in enumerate(rows(pq.ParquetFile(path),["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            key=(name,idx)
            if key not in wanted:
                continue
            p=wanted[key]
            require(key not in seen,"Duplicate target replay")
            seen.add(key)
            require(all(p[k]==v for k,v in metadata_record(spec,idx,row).items()),"Metadata replay drift")
            require(digest(row["pdf"])==p["pdf_sha256"] and not bounds_diagnostics(row),"Source identity or bounds drift")
            audit=pdf_audit(row)
            require(audit["status"]=="DIAGNOSTIC_ONLY" and audit["points"]==p["pdf_points"],"Source frame drift")
            refs=source_regions(row,p)
            require(refs==p["regions"],"Source region replay drift")
            tmp=root/"source.pdf"
            tmp.write_bytes(row["pdf"])
            try:
                page=source_page(tmp,p["page_id"])
            finally:
                tmp.unlink()
            require(max(abs(a-b) for a,b in zip([page.width,page.height],p["pdf_points"],strict=True))<1e-6,"Native frame drift")
            expected={k:p[k] for k in ("stages","channel_counts","lost_D4_matched_ids","gained_D4_matched_ids")}
            details.append({"page_id":p["page_id"],"document_key":p["document_key"],"regions":attribute(page,refs,fresh["controls"],expected)})
        path.unlink()
    require(seen==set(wanted),"Incomplete failure replay")
    causes=Counter(r["diagnostic"] for p in details for r in p["regions"])
    misses=sum(v for k,v in causes.items() if k!="RETAINED")
    require(misses==report["evaluated_annotations"]-report["totals"].get("INTEGRATED",{}).get("matched",0),"Miss partition drift")
    require(sum(r["lost_D4_match"] for p in details for r in p["regions"])==len(report["lost_D4_matched_ids"]),"Lost D4 match accounting drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"fresh_pin":pin,
            "scope":"EXPOSED_FRESH_DRAFT_FAILURE_DIAGNOSTIC","roster_replay":"EXACT",
            "selected_pages":report["selected_pages"],"page_status":report["page_status"],"blocked_reasons":report["blocked_reasons"],
            "selection_complete":inv["selection_complete"],"selected_counts":inv["selected_counts"],
            "selected_annotations":report["selected_annotations"],"evaluated_annotations":report["evaluated_annotations"],
            "blocked_annotations":report["blocked_annotations"],"replayed_failure_pages":len(details),
            "failure_partition":{k:v for k,v in causes.items() if k!="RETAINED"},"target_page_region_counts":dict(causes),
            "lost_D4_matches":len(report["lost_D4_matched_ids"]),"pages":details,
            "adoption":"BLOCKED","rights":"PENDING","independent_review":"PENDING","detector_evaluation":"NOT_EVALUATED",
            "geometry_reference":"BLOCKED","semantic_reference":"BLOCKED","final_holdout":"NOT_EVALUATED","rule_tuning":False,"default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    r=run(a.archive,a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!="pages"},sort_keys=True))


if __name__=="__main__":
    main()
