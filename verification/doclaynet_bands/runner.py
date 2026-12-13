"""Reference-free vertical band generation with exact D3 preservation."""
import argparse
import json
import math
from itertools import product
from statistics import median
from collections import Counter
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_detector.runner import source_page
from verification.doclaynet_localization.runner import PLAN as LOCAL_PLAN,load_archive,validate_page
from verification.doclaynet_screening_audit.runner import gate_diagnostic,signature
from verification.doclaynet_additive.runner import replay_features,choose,frontier
from verification.reference_review import normalize
from verification.reference_localization import iou
from verification.recall_screening.screen import edges,matching
from verification.recall_first.generation import Pool,line_groups,windows

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d19/band_plan.json"


def merge_bands(page,ids,tolerance):
    """Connected vertical intervals; ordering does not depend on annotations."""
    require(math.isfinite(tolerance) and tolerance>=0,"Invalid band tolerance")
    groups=[]
    end=None
    for i in sorted(ids,key=lambda j:(page.lines[j].bbox[1],page.lines[j].bbox[3],j)):
        box=page.lines[i].bbox
        if end is None or box[1]>end+tolerance:
            groups.append([])
            end=box[3]
        groups[-1].append(i)
        end=max(end,box[3])
    return groups


def new_candidates(page,config,existing):
    heights=[g.bbox[3]-g.bbox[1] for l in page.lines for g in l.features
             if math.isfinite(g.bbox[3]-g.bbox[1]) and g.bbox[3]>g.bbox[1]]
    if not heights:
        return []
    tol=median(heights)*config["gap_scale"]
    pool=Pool(page)
    for seq in line_groups(page):
        groups=merge_bands(page,seq,tol)
        for group in windows(groups,config["max_bands"]):
            pool.add_lines([i for band in group for i in band],"vertical_band")
    out=[]
    for key in sorted(pool.items):
        refs,box=key
        normal=normalize(box,page.width,page.height)
        token=canonical([normal,refs])
        if token in existing:
            continue
        line_refs=[page.lines[i].ref for i in pool.items[key]["lines"]]
        out.append({"candidate_id":digest(canonical(["vertical_band",page.paper,normal,refs])),
                    "bbox_1000":normal,"glyph_refs":refs,"line_refs":line_refs})
    require(len({q["candidate_id"] for q in out})==len(out),"Duplicate new candidate ID")
    return out


def evaluate(refs,qs):
    es=edges([{"bbox":r["bbox_1000"]} for r in refs],[q["bbox_1000"] for q in qs])
    covered,owners=matching(es,(1<<len(qs))-1)
    ids={refs[i]["region_id"] for i in owners.values()}
    return {"candidates":len(qs),"covered":covered,"matched":len(ids),"matched_ids":ids},owners


def page_trials(page,refs,qs,configs):
    base,_=evaluate(refs,qs)
    base_ids=base["matched_ids"]
    existing={canonical([q["bbox_1000"],sorted(q["glyph_refs"])]) for q in qs}
    require(len(existing)==len(qs),"Duplicate baseline native membership")
    out=[]
    for cfg in configs:
        additions=new_candidates(page,cfg,existing)
        all_q=qs+additions
        r,owners=evaluate(refs,all_q)
        ids=r["matched_ids"]
        require(r["covered"]>=base["covered"] and r["matched"]>=base["matched"],"Additive generation regression")
        trace=[]
        for j,i in owners.items():
            rid=refs[i]["region_id"]
            if rid not in base_ids:
                trace.append({"page_id":page.paper,"region_id":rid,"candidate":all_q[j],
                              "new_candidate":j>=len(qs),"iou":iou(refs[i]["bbox_1000"],all_q[j]["bbox_1000"])})
        out.append({**r,"lost":base_ids-ids,"recovered":ids-base_ids,"recovery_evidence":trace})
    return base,out


def run(candidate_archive,source_archive,audit_archive,root):
    import pyarrow.parquet as pq
    plan=json.loads(PLAN.read_text())
    pin=plan["audit_pin"]
    local=json.loads(LOCAL_PLAN.read_text())
    c=load_archive(candidate_archive,local["artifacts"]["candidate"])
    s=load_archive(source_archive,local["artifacts"]["source"])
    audit=load_archive(audit_archive,pin)
    require(audit["prior_replay"]=="EXACT_CANDIDATE_AND_REGION_RECORDS","Prior native replay missing")
    require(audit["adoption"]==s["adoption"]==c["geometry_reference"]=="BLOCKED","Unexpected adoption")
    require(c["reference_manifest_sha256"]==s["reference_manifest_sha256"]==local["manifest_sha256"],"Manifest link mismatch")
    require(c["source_pins"]==s["source_pins"],"Source pin mismatch")
    require(audit["diagnostics"]=={"D3_BELOW_THRESHOLD":1,"D4_COVERED":76,"D4_REMOVED_ALL_THRESHOLD_CANDIDATES":7},"Prior diagnosis drift")
    causes=Counter(k for r in audit["screening_losses"] for k in r["single_gate_recovery"])
    require(causes=={"seed":5,"mean_words":1,"blocked":1},"Prior screening attribution drift")
    config=c["config"]
    frozen=json.loads((PLAN.parents[1]/"rev04e05z_r1d14/detector_plan.json").read_text())
    require(config==frozen["controls"]["D4"],"Frozen D4 drift")
    space=plan["protocol"]["space"]
    configs=[{"id":i,"gap_scale":g,"max_bands":n} for i,(g,n) in enumerate(product(space["gap_scales"],space["max_bands"]))]
    require(len(configs)==plan["protocol"]["expected_trials"],"Trial count drift")
    cp={p["page_id"]:p for p in c["pages"]}
    sp={p["page_id"]:p for p in s["pages"]}
    ap={p["page_id"]:p for p in audit["pages"]}
    require(len(cp)==len(c["pages"])==len(sp)==len(s["pages"])==len(ap)==len(audit["pages"])==60 and set(cp)==set(sp)==set(ap),"Page roster drift")
    wanted={(p["source"]["shard"],p["source"]["row"]):p for p in sp.values()}
    require(len(wanted)==60,"Duplicate source locator")
    require(not set(wanted)&{(q["shard"],q["row"]) for q in s["quarantined_rows"]},"Quarantined source selected")
    shard_plan=json.loads(SHARD_PLAN.read_text())
    root.mkdir(parents=True,exist_ok=False)
    trials=[{"config":cfg,"candidates":0,"covered":0,"matched":0,"negative_candidates":0,
             "positive_candidates":0,"matched_ids":set(),"lost":set(),"recovered":set(),"recovery_evidence":[]} for cfg in configs]
    baseline=Counter()
    baseline_ids=set()
    all_refs=set()
    seen=set()
    page_count=Counter()
    for spec in shard_plan["shards"]:
        require(spec["path"].startswith("data/train-"),"Nontraining source forbidden")
        path=root/Path(spec["path"]).name
        size=download(resolve(shard_plan["source"],spec),path,spec["sha256"],spec["bytes"])
        require(size==spec["bytes"],"Shard byte count mismatch")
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
            ids={r["region_id"] for r in refs}
            require(len(ids)==len(refs) and not ids&all_refs,"Duplicate region")
            all_refs.update(ids)
            temp=root/"source.pdf"
            temp.write_bytes(row["pdf"])
            try:
                page=source_page(temp,pid)
            finally:
                temp.unlink()
            require([page.width,page.height]==cp[pid]["points"],"Native frame mismatch")
            fs,failures=replay_features(page,qs,config)
            controls,details=gate_diagnostic(refs,qs,failures)
            actual={"page_id":pid,"annotation_role":p["annotation_role"],"controls":controls,
                    "failure_signatures":dict(Counter(signature(f) for f in failures)),"regions":details}
            require(actual==ap[pid],"Exact prior audit page replay mismatch")
            base,results=page_trials(page,refs,qs,configs)
            require({k:base[k] for k in ("candidates","covered","matched")}==controls["D3"],"D3 replay mismatch")
            baseline.update({k:base[k] for k in ("candidates","covered","matched")})
            baseline_ids.update(base["matched_ids"])
            role=p["annotation_role"]
            page_count[role]+=1
            for t,r in zip(trials,results,strict=True):
                for k in ("candidates","covered","matched"):
                    t[k]+=r[k]
                t[role+"_candidates"]+=r["candidates"]
                for k in ("matched_ids","lost","recovered"):
                    t[k].update(r[k])
                t["recovery_evidence"].extend(r["recovery_evidence"])
            print(json.dumps({"replayed_pages":len(seen),"page_id":pid}),flush=True)
        path.unlink()
    require(seen==set(wanted) and page_count=={"positive":30,"negative":30} and len(all_refs)==84,"Source scope drift")
    require(dict(baseline)==audit["controls"]["D3"]=={"candidates":53453,"covered":83,"matched":83},"Baseline aggregate drift")
    require(len(baseline_ids)==83,"Baseline reference identity drift")
    for t in trials:
        require(t["matched"]==len(t["matched_ids"]) and t["lost"]==baseline_ids-t["matched_ids"] and t["recovered"]==t["matched_ids"]-baseline_ids,"Match identity accounting mismatch")
        require(t["candidates"]==t["negative_candidates"]+t["positive_candidates"] and 53453<=t["candidates"],"Candidate accounting mismatch")
        require(83<=t["matched"]<=t["covered"]<=84,"Coverage scope mismatch")
        for k in ("matched_ids","lost","recovered"):
            t[k]=sorted(t[k])
        t["added_candidates"]=t["candidates"]-53453
    selected=choose(trials,84)
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"audit_pin":pin,
            "prior_replay":"EXACT_CANDIDATE_AND_SCREENING_AUDIT_RECORDS","scope":"EXPOSED_DEVELOPMENT_HYPOTHESIS_SEARCH",
            "baseline":dict(baseline),"baseline_matched_ids":sorted(baseline_ids),
            "trial_count":len(trials),"full_recovery_settings":sum(t["covered"]==t["matched"]==84 and not t["lost"] for t in trials),
            "selected":selected,"frontier_trial_ids":frontier(trials),"trials":trials,
            "screening_integration":"DEFERRED","geometry_reference":"BLOCKED","semantic_reference":"BLOCKED",
            "adoption":"BLOCKED","independent_review":"PENDING","rights":"PENDING","detector_evaluation":"NOT_EVALUATED",
            "final_holdout":"NOT_EVALUATED","default_changed":False,
            "limitations":["New vertical-band hypotheses are unclassified; no screening integration.",
                           "Selection is tuned on exposed unadjudicated development annotations, not independent validation.",
                           "Unassigned candidates are not false positives. No precision or accepted recall.",
                           "Fresh document-level evaluation and independent reference/rights review required."]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("candidate_archive","source_archive","audit_archive","temporary_root"):
        p.add_argument(name,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    r=run(a.candidate_archive,a.source_archive,a.audit_archive,a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    summary={k:v for k,v in r.items() if k not in ("trials","baseline_matched_ids")}
    if summary["selected"]:
        summary["selected"]={k:v for k,v in summary["selected"].items() if k not in ("matched_ids","recovery_evidence")}
    print(json.dumps(summary,sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
