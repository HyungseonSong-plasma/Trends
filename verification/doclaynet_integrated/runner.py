"""Replay and combine selected screening and vertical-band proposal channels."""
import argparse
import json
from collections import Counter
from itertools import product
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_detector.runner import source_page
from verification.doclaynet_localization.runner import PLAN as LOCAL_PLAN,load_archive,validate_page,diagnose
from verification.doclaynet_screening_audit.runner import gate_diagnostic,signature
from verification.doclaynet_additive.runner import PLAN as ADD_PLAN,replay_features,choose,accepts
from verification.doclaynet_bands.runner import PLAN as BAND_PLAN,new_candidates,evaluate
from verification.recall_screening.screen import configurations
from verification.reference_localization import valid_box

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d20/integration_plan.json"


def selected_profile(report,configs,target):
    require(report["adoption"]=="BLOCKED" and report["default_changed"] is False,"Unexpected adoption")
    trials=report["trials"]
    require(len(trials)==len(configs)==report["trial_count"],"Trial roster count mismatch")
    require([t["config"] for t in trials]==list(configs),"Frozen configuration roster mismatch")
    selected=choose(trials,target)
    require(selected==report["selected"],"Archived selection mismatch")
    require(selected is not None,"Full-recovery profile unavailable; integration blocked")
    return selected


def combine(qs,fs,baseline,alternative,bands):
    require(len(qs)==len(fs),"Feature count mismatch")
    existing={canonical([q["bbox_1000"],sorted(q["glyph_refs"])]) for q in qs}
    require(len(existing)==len(qs),"Duplicate D3 native proposal")
    kept=[]
    for q,f in zip(qs,fs,strict=True):
        d4="D4" in q["stages"]
        if accepts(f,baseline,alternative):
            kept.append({**q,"channel":"D4" if d4 else "ADDITIVE_SCREENING"})
        else:
            require(not d4,"D4 candidate removed")
    for q in bands:
        token=canonical([q["bbox_1000"],sorted(q["glyph_refs"])])
        require(token not in existing,"Band duplicates existing native proposal")
        existing.add(token)
        kept.append({**q,"channel":"VERTICAL_BAND_UNCLASSIFIED"})
    require(len({q["candidate_id"] for q in kept})==len(kept),"Duplicate integrated identity")
    require(all(valid_box(q["bbox_1000"]) and q["glyph_refs"] and q["line_refs"] for q in kept),"Invalid integrated provenance")
    return kept


def area_summary(qs):
    out={}
    for q in qs:
        x0,y0,x1,y1=q["bbox_1000"]
        a=(x1-x0)*(y1-y0)/1_000_000
        c=out.setdefault(q["channel"],{"count":0,"area_fraction_sum":0.0,"max_area_fraction":0.0,"area_ge_half_page":0})
        c["count"]+=1
        c["area_fraction_sum"]+=a
        c["max_area_fraction"]=max(c["max_area_fraction"],a)
        c["area_ge_half_page"]+=a>=.5
    return out


def summarize_page(refs,qs,fs,config,alternative,bands):
    fused=combine(qs,fs,config,alternative,bands)
    d4=[q for q in fused if q["channel"]=="D4"]
    add=[q for q in fused if q["channel"]!="VERTICAL_BAND_UNCLASSIFIED"]
    stages={"D3":qs,"D4":d4,"R1D18":add,"R1D19":qs+bands,"INTEGRATED":fused}
    reports={}
    for name,items in stages.items():
        counts,_=evaluate(refs,items)
        reports[name]=counts
    require(reports["D4"]["matched_ids"]<=reports["R1D18"]["matched_ids"],"Screening baseline match lost")
    require(reports["R1D18"]["matched_ids"]<=reports["INTEGRATED"]["matched_ids"],"Integrated screening match lost")
    require(reports["INTEGRATED"]["matched"]<=reports["R1D19"]["matched"],"Integrated exceeds generation pool")
    traces=diagnose(refs,[{**q,"stages":["D3","D4"]} for q in fused])["regions"]
    channel={q["candidate_id"]:q["channel"] for q in fused}
    for t in traces:
        t["matched_channel"]=channel.get(t["D4"]["matched_candidate_id"])
        t["best_channel"]=channel.get(t["D4"]["best_candidate_id"])
    return reports,fused,traces,area_summary(fused)


def run(candidate_archive,source_archive,audit_archive,add_archive,band_archive,root):
    import pyarrow.parquet as pq
    plan=json.loads(PLAN.read_text())
    local=json.loads(LOCAL_PLAN.read_text())
    bp=json.loads(BAND_PLAN.read_text())
    ap=json.loads(ADD_PLAN.read_text())
    c=load_archive(candidate_archive,local["artifacts"]["candidate"])
    s=load_archive(source_archive,local["artifacts"]["source"])
    audit=load_archive(audit_archive,bp["audit_pin"])
    add=load_archive(add_archive,plan["screening_pin"])
    band=load_archive(band_archive,json.loads(PLAN.with_name("band_pin.json").read_text()))
    require(add["plan_sha256"]==digest(ADD_PLAN.read_bytes()) and band["plan_sha256"]==digest(BAND_PLAN.read_bytes()),"Selection plan digest mismatch")
    ac=configurations({"space":ap["controls"]["space"]})
    space=bp["protocol"]["space"]
    bc=[{"id":i,"gap_scale":g,"max_bands":n} for i,(g,n) in enumerate(product(space["gap_scales"],space["max_bands"]))]
    selected_add=selected_profile(add,ac,83)
    selected_band=selected_profile(band,bc,84)
    require(audit["prior_replay"]=="EXACT_CANDIDATE_AND_REGION_RECORDS","Prior audit replay missing")
    require(c["geometry_reference"]==s["adoption"]==audit["adoption"]=="BLOCKED","Unexpected reference adoption")
    require(c["reference_manifest_sha256"]==s["reference_manifest_sha256"]==local["manifest_sha256"],"Manifest mismatch")
    require(c["source_pins"]==s["source_pins"],"Source pin mismatch")
    config=c["config"]
    frozen=json.loads((PLAN.parents[1]/"rev04e05z_r1d14/detector_plan.json").read_text())
    require(config==frozen["controls"]["D4"],"Frozen D4 drift")
    cp={p["page_id"]:p for p in c["pages"]}
    sp={p["page_id"]:p for p in s["pages"]}
    au={p["page_id"]:p for p in audit["pages"]}
    require(len(cp)==len(c["pages"])==len(sp)==len(s["pages"])==len(au)==len(audit["pages"])==60 and set(cp)==set(sp)==set(au),"Page roster drift")
    wanted={(p["source"]["shard"],p["source"]["row"]):p for p in sp.values()}
    require(len(wanted)==60 and not set(wanted)&{(q["shard"],q["row"]) for q in s["quarantined_rows"]},"Invalid source roster")
    shard_plan=json.loads(SHARD_PLAN.read_text())
    root.mkdir(parents=True,exist_ok=False)
    seen=set()
    ref_ids=set()
    totals={}
    ids={}
    roles={}
    pages=[]
    channel_totals={}
    all_candidates=set()
    for spec in shard_plan["shards"]:
        require(spec["path"].startswith("data/train-"),"Nontraining source forbidden")
        path=root/Path(spec["path"]).name
        size=download(resolve(shard_plan["source"],spec),path,spec["sha256"],spec["bytes"])
        require(size==spec["bytes"],"Shard bytes mismatch")
        for idx,row in enumerate(rows(pq.ParquetFile(path),["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            key=(spec["path"],idx)
            if key not in wanted:
                continue
            require(key not in seen,"Duplicate source row")
            seen.add(key)
            p=wanted[key]
            pid=p["page_id"]
            require(row["metadata"]["page_hash"]==p["source"]["page_hash"] and digest(row["pdf"])==p["source"]["pdf_sha256"],"Source identity mismatch")
            require(not bounds_diagnostics(row) and row["category_id"].count(3)==len(p["formula_regions"]),"Source annotation drift")
            refs,qs=validate_page(p,cp[pid])
            rids={r["region_id"] for r in refs}
            require(len(rids)==len(refs) and not rids&ref_ids,"Duplicate region ID")
            ref_ids.update(rids)
            tmp=root/"source.pdf"
            tmp.write_bytes(row["pdf"])
            try:
                page=source_page(tmp,pid)
            finally:
                tmp.unlink()
            require([page.width,page.height]==cp[pid]["points"],"Native frame mismatch")
            fs,failures=replay_features(page,qs,config)
            controls,details=gate_diagnostic(refs,qs,failures)
            actual={"page_id":pid,"annotation_role":p["annotation_role"],"controls":controls,
                    "failure_signatures":dict(Counter(signature(f) for f in failures)),"regions":details}
            require(actual==au[pid],"Prior screening audit replay mismatch")
            existing={canonical([q["bbox_1000"],sorted(q["glyph_refs"])]) for q in qs}
            bands=new_candidates(page,selected_band["config"],existing)
            reports,fused,traces,areas=summarize_page(refs,qs,fs,config,selected_add["config"],bands)
            role=p["annotation_role"]
            for name,r in reports.items():
                counts={k:r[k] for k in ("candidates","covered","matched")}
                totals.setdefault(name,Counter()).update(counts)
                roles.setdefault(role,{}).setdefault(name,Counter()).update(counts)
                ids.setdefault(name,set()).update(r["matched_ids"])
            for name,a in areas.items():
                z=channel_totals.setdefault(name,{"count":0,"area_fraction_sum":0.0,"max_area_fraction":0.0,"area_ge_half_page":0})
                for k in ("count","area_fraction_sum","area_ge_half_page"):
                    z[k]+=a[k]
                z["max_area_fraction"]=max(z["max_area_fraction"],a["max_area_fraction"])
            for q in fused:
                require(q["candidate_id"] not in all_candidates,"Duplicate global candidate ID")
                all_candidates.add(q["candidate_id"])
            pages.append({"page_id":pid,"annotation_role":role,"stages":{k:{**v,"matched_ids":sorted(v["matched_ids"])} for k,v in reports.items()},
                          "channel_areas":areas,"regions":traces,"candidates":fused})
            print(json.dumps({"replayed_pages":len(seen),"page_id":pid}),flush=True)
        path.unlink()
    require(seen==set(wanted) and len(ref_ids)==84 and Counter(p["annotation_role"] for p in pages)=={"positive":30,"negative":30},"Scope drift")
    for stage,expected in (("D3",band["baseline"]),("D4",add["baseline"]),("R1D18",selected_add),("R1D19",selected_band)):
        require(dict(totals[stage])=={k:expected[k] for k in ("candidates","covered","matched")},"Stage aggregate replay mismatch: "+stage)
    for stage,expected in (("D3",band["baseline_matched_ids"]),("D4",add["baseline_matched_ids"]),("R1D18",selected_add["matched_ids"]),("R1D19",selected_band["matched_ids"])):
        require(ids[stage]==set(expected),"Stage matched identities drift: "+stage)
    for stage,expected in (("R1D18",selected_add),("R1D19",selected_band)):
        for role in ("positive","negative"):
            require(roles[role][stage]["candidates"]==expected[role+"_candidates"],"Stage role count drift")
    require(sum(a["count"] for a in channel_totals.values())==len(all_candidates)==totals["INTEGRATED"]["candidates"],"Integrated count mismatch")
    require(totals["INTEGRATED"]["candidates"]==selected_add["candidates"]+selected_band["added_candidates"],"Union count mismatch")
    full=ids["INTEGRATED"]==ref_ids and totals["INTEGRATED"]["covered"]==totals["INTEGRATED"]["matched"]==84
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"prior_replay":"EXACT_SELECTED_STAGE_COUNTS_AND_MATCH_IDS",
            "scope":"EXPOSED_DEVELOPMENT_PROPOSAL_FUSION","selected_screening":selected_add["config"],"selected_band":selected_band["config"],
            "totals":totals,"by_annotation_role":roles,"channel_areas":channel_totals,"pages":pages,
            "development_target":"MET" if full else "NOT_MET","unmatched_region_ids":sorted(ref_ids-ids["INTEGRATED"]),
            "geometry_reference":"BLOCKED","semantic_reference":"BLOCKED","adoption":"BLOCKED","independent_review":"PENDING",
            "rights":"PENDING","detector_evaluation":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","default_changed":False,
            "limitations":["Band proposals are unclassified and may overmerge content.",
                           "Area fractions are per-proposal sums, not disjoint page coverage.",
                           "Exposed development annotations are not adjudicated gold; no accepted recall, precision or semantic claim."]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("candidate_archive","source_archive","audit_archive","add_archive","band_archive","temporary_root"):
        p.add_argument(name,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    r=run(a.candidate_archive,a.source_archive,a.audit_archive,a.add_archive,a.band_archive,a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!="pages"},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
