"""Additive screening experiments; frozen D4 hypotheses are never removed."""
import argparse
import json
from collections import Counter
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_detector.runner import source_page
from verification.doclaynet_localization.runner import PLAN as LOCAL_PLAN,load_archive,validate_page
from verification.doclaynet_screening_audit.runner import failed_predicates,gate_diagnostic,signature
from verification.reference_review import normalize
from verification.recall_screening.screen import generate,passes,matching,masks,kept_mask,edges,configurations

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d18/additive_plan.json"


def accepts(feature,baseline,alternative):
    return all(passes(feature,k,v) for k,v in baseline.items() if k!="id") or all(
        passes(feature,k,v) for k,v in alternative.items() if k!="id")


def page_trials(refs,qs,fs,failures,space,configs):
    require(len(qs)==len(fs)==len(failures),"Feature count mismatch")
    base=sum(1<<j for j,f in enumerate(failures) if not f)
    es=edges([{"bbox":r["bbox_1000"]} for r in refs],[q["bbox_1000"] for q in qs])
    base_covered,base_owners=matching(es,base)
    base_ids={refs[i]["region_id"] for i in base_owners.values()}
    cache=masks(fs,space)
    out=[]
    for c in configs:
        mask=base|kept_mask(cache,c,len(qs))
        require(mask&base==base,"Baseline candidate removed")
        covered,owners=matching(es,mask)
        ids={refs[i]["region_id"] for i in owners.values()}
        require(covered>=base_covered and len(ids)>=len(base_ids),"Additive matching regression")
        out.append({"candidates":mask.bit_count(),"covered":covered,"matched":len(ids),
                    "matched_ids":ids,"lost":base_ids-ids,"recovered":ids-base_ids})
    return {"candidates":base.bit_count(),"covered":base_covered,"matched":len(base_ids),
            "matched_ids":base_ids},out


def choose(trials,target):
    eligible=[t for t in trials if t["covered"]==t["matched"]==target and not t["lost"]]
    return min(eligible,key=lambda t:(t["candidates"],t["negative_candidates"],t["config"]["id"]),default=None)


def frontier(trials):
    best={}
    for t in trials:
        if t["lost"]:
            continue
        k=(t["matched"],t["candidates"])
        if k not in best or (t["negative_candidates"],t["config"]["id"])<(best[k]["negative_candidates"],best[k]["config"]["id"]):
            best[k]=t
    return [best[k]["config"]["id"] for k in sorted(best,key=lambda k:(-k[0],k[1]))
            if not any(a>=k[0] and b<=k[1] and (a,b)!=k for a,b in best)]


def replay_features(page,archived,config):
    pool,keys,features=generate(page)
    require(len(keys)==len(features)==len(archived),"Candidate replay count mismatch")
    failures=[]
    for i,(key,f,q) in enumerate(zip(keys,features,archived,strict=True)):
        line_ids=pool.items[key]["lines"]
        line_refs=[page.lines[j].ref for j in sorted(line_ids)]
        glyph_refs=sorted({g for j in line_ids for g in page.lines[j].glyphs})
        box=normalize(key[1],page.width,page.height)
        ident=digest(canonical([page.paper,i,box,line_refs]))
        failed=failed_predicates(f,config)
        actual={"candidate_id":ident,"bbox_1000":box,"line_refs":line_refs,"glyph_refs":glyph_refs,
                "stages":["D3"] if failed else ["D3","D4"]}
        require(canonical(actual)==canonical(q),f"Archived candidate replay mismatch: {page.paper}:{i}")
        failures.append(failed)
    return features,failures


def run(candidate_archive,source_archive,audit_archive,root):
    import pyarrow.parquet as pq
    plan=json.loads(PLAN.read_text())
    pin=json.loads(PLAN.with_name("audit_pin.json").read_text())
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
    space=plan["controls"]["space"]
    configs=configurations({"space":space})
    require(len(configs)==plan["controls"]["expected_trials"],"Trial count drift")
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
             "positive_candidates":0,"matched_ids":set(),"lost":set(),"recovered":set()} for cfg in configs]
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
            base,results=page_trials(refs,qs,fs,failures,space,configs)
            require({k:base[k] for k in ("candidates","covered","matched")}==controls["D4"],"D4 replay mismatch")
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
            print(json.dumps({"replayed_pages":len(seen),"page_id":pid}),flush=True)
        path.unlink()
    require(seen==set(wanted) and page_count=={"positive":30,"negative":30} and len(all_refs)==84,"Source scope drift")
    require(dict(baseline)==audit["controls"]["D4"]=={"candidates":13229,"covered":76,"matched":76},"Baseline aggregate drift")
    require(len(baseline_ids)==76,"Baseline reference identity drift")
    for t in trials:
        require(t["matched"]==len(t["matched_ids"]) and t["lost"]==baseline_ids-t["matched_ids"] and t["recovered"]==t["matched_ids"]-baseline_ids,"Match identity accounting mismatch")
        require(t["candidates"]==t["negative_candidates"]+t["positive_candidates"] and 13229<=t["candidates"]<=53453,"Candidate accounting mismatch")
        require(76<=t["matched"]<=t["covered"]<=83,"Coverage scope mismatch")
        for k in ("matched_ids","lost","recovered"):
            t[k]=sorted(t[k])
        t["added_candidates"]=t["candidates"]-13229
    selected=choose(trials,83)
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"audit_pin":pin,
            "prior_replay":"EXACT_CANDIDATE_AND_SCREENING_AUDIT_RECORDS","scope":"EXPOSED_DEVELOPMENT_HYPOTHESIS_SEARCH",
            "baseline":dict(baseline),"baseline_matched_ids":sorted(baseline_ids),
            "trial_count":len(trials),"full_recovery_settings":sum(t["covered"]==t["matched"]==83 and not t["lost"] for t in trials),
            "selected":selected,"frontier_trial_ids":frontier(trials),"trials":trials,
            "generation_miss_outside_scope":1,"geometry_reference":"BLOCKED","semantic_reference":"BLOCKED",
            "adoption":"BLOCKED","independent_review":"PENDING","rights":"PENDING","detector_evaluation":"NOT_EVALUATED",
            "final_holdout":"NOT_EVALUATED","default_changed":False,
            "limitations":["Additive screening only; no new D3 generation.",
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
        summary["selected"]={k:v for k,v in summary["selected"].items() if k!="matched_ids"}
    print(json.dumps(summary,sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
