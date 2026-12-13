"""Replay source features and attribute D4 removals without tuning."""
import argparse
import json
from collections import Counter
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_detector.runner import source_page
from verification.doclaynet_localization.runner import PLAN as LOCAL_PLAN,load_archive,validate_page,diagnose
from verification.reference_review import normalize
from verification.reference_localization import iou
from verification.recall_screening.screen import generate,passes,matching

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d17/screening_plan.json"
GATES=("max_lines","seed","mean_words","blocked","gutter","labels")


def failed_predicates(feature,config):
    require(set(config)==set(GATES)|{"id"},"Unexpected gate roster")
    return tuple(k for k in GATES if not passes(feature,k,config[k]))


def signature(failures):
    return "+".join(failures) if failures else "PASS"


def minimal_sets(failures):
    sets={frozenset(f) for f in failures}
    return [list(k for k in GATES if k in s) for s in sorted(sets,key=lambda s:(len(s),tuple(sorted(s))))
            if not any(t<s for t in sets)]


def gate_diagnostic(refs,qs,failures):
    require(len(qs)==len(failures),"Gate trace count mismatch")
    scores=[[iou(r["bbox_1000"],q["bbox_1000"]) for q in qs] for r in refs]
    edges=tuple(tuple(j for j in sorted(range(len(qs)),key=lambda j:(-row[j],j)) if row[j]>=.5) for row in scores)
    options={"D3":set(GATES),"D4":set()}
    options.update({"without_"+k:{k} for k in GATES})
    controls={}
    for name,ignored in options.items():
        eligible=[j for j,f in enumerate(failures) if set(f)<=ignored]
        mask=sum(1<<j for j in eligible)
        covered,owners=matching(edges,mask)
        controls[name]={"candidates":len(eligible),"covered":covered,"matched":len(owners)}
    details=[]
    for r,row,edge in zip(refs,scores,edges,strict=True):
        d4=[j for j in edge if not failures[j]]
        cause="D4_COVERED" if d4 else "D4_REMOVED_ALL_THRESHOLD_CANDIDATES" if edge else "D3_BELOW_THRESHOLD"
        details.append({"region_id":r["region_id"],"diagnostic":cause,
                        "threshold_candidates":len(edge),"retained_threshold_candidates":len(d4),
                        "threshold_failure_signatures":dict(Counter(signature(failures[j]) for j in edge)),
                        "minimal_failure_sets":minimal_sets([failures[j] for j in edge]),
                        "single_gate_recovery":[k for k in GATES if not d4 and any(set(failures[j])<={k} for j in edge)],
                        "best_D3_iou":max(row,default=0.0)})
    return controls,details


def geometry_detail(page,ref,qs):
    box=ref["bbox_1000"]
    x0,y0,x1,y1=box
    area=(x1-x0)*(y1-y0)
    inside=[]
    for line in page.lines:
        for g in line.features:
            b=normalize(g.bbox,page.width,page.height)
            x=(b[0]+b[2])/2
            y=(b[1]+b[3])/2
            if x0<=x<=x1 and y0<=y<=y1:
                inside.append((g.ref,b,line.ref))
    env=[min(b[0] for _,b,_ in inside),min(b[1] for _,b,_ in inside),
         max(b[2] for _,b,_ in inside),max(b[3] for _,b,_ in inside)] if inside else None
    best=max(qs,key=lambda q:iou(box,q["bbox_1000"]),default=None)
    result={"native_glyph_centers_inside":len(inside),"native_lines_inside":len({l for _,_,l in inside}),
            "native_glyph_envelope":env,"native_glyph_envelope_iou":iou(box,env) if env and env[2]>env[0] and env[3]>env[1] else None,
            "best_candidate":None}
    if best is not None:
        b=best["bbox_1000"]
        inter=max(0,min(x1,b[2])-max(x0,b[0]))*max(0,min(y1,b[3])-max(y0,b[1]))
        result["best_candidate"]={"candidate_id":best["candidate_id"],"bbox":b,"iou":iou(box,b),
                                  "reference_area_covered":inter/area,
                                  "candidate_area_inside_reference":inter/((b[2]-b[0])*(b[3]-b[1]))}
    return result


def replay_page(page,archived,config):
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
    return failures


def run(candidate_archive,source_archive,prior_archive,root):
    import pyarrow.parquet as pq
    plan=json.loads(PLAN.read_text())
    local_plan=json.loads(LOCAL_PLAN.read_text())
    c=load_archive(candidate_archive,local_plan["artifacts"]["candidate"])
    s=load_archive(source_archive,local_plan["artifacts"]["source"])
    prior=load_archive(prior_archive,plan["prior"])
    require(prior["adoption"]==s["adoption"]=="BLOCKED","Unexpected reference adoption")
    require(prior["artifact_pins"]==local_plan["artifacts"],"Prior artifact links mismatch")
    require(c["reference_manifest_sha256"]==s["reference_manifest_sha256"]==prior["reference_manifest_sha256"]==local_plan["manifest_sha256"],"Manifest link mismatch")
    require(c["source_pins"]==s["source_pins"],"Source pins mismatch")
    config=c["config"]
    frozen=json.loads((PLAN.parents[1]/"rev04e05z_r1d14/detector_plan.json").read_text())
    require(config==frozen["controls"]["D4"],"Frozen D4 drift")
    cp={p["page_id"]:p for p in c["pages"]}
    pp={p["page_id"]:p for p in prior["pages"]}
    sp={p["page_id"]:p for p in s["pages"]}
    require(len(cp)==len(c["pages"])==len(pp)==len(prior["pages"])==len(sp)==len(s["pages"])==60 and set(cp)==set(pp)==set(sp),"Page scope mismatch")
    wanted={(p["source"]["shard"],p["source"]["row"]):p for p in sp.values()}
    require(len(wanted)==60,"Duplicate source locator")
    shard_plan=json.loads(SHARD_PLAN.read_text())
    root.mkdir(parents=True,exist_ok=False)
    records=[]
    seen=set()
    totals={}
    role_totals={}
    signatures=Counter()
    causes=Counter()
    loss_details=[]
    missing=[]
    for spec in shard_plan["shards"]:
        require(spec["path"].startswith("data/train-"),"Nontraining source forbidden")
        path=root/Path(spec["path"]).name
        size=download(resolve(shard_plan["source"],spec),path,spec["sha256"],spec["bytes"])
        require(size==spec["bytes"],"Pinned shard byte count mismatch")
        for idx,row in enumerate(rows(pq.ParquetFile(path),["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            key=(spec["path"],idx)
            if key not in wanted:
                continue
            require(key not in seen,"Duplicate source row")
            seen.add(key)
            p=wanted[key]
            pid=p["page_id"]
            require(row["metadata"]["page_hash"]==p["source"]["page_hash"] and digest(row["pdf"])==p["source"]["pdf_sha256"],"Source identity mismatch")
            require(not bounds_diagnostics(row),"Invalid source bounds")
            require(row["category_id"].count(3)==len(p["formula_regions"]),"Source region count mismatch")
            refs,qs=validate_page(p,cp[pid])
            d=diagnose(refs,qs)
            require({"page_id":pid,"annotation_role":p["annotation_role"],**d}==pp[pid],"Prior localization replay mismatch")
            temp=root/"source.pdf"
            temp.write_bytes(row["pdf"])
            try:
                page=source_page(temp,pid)
            finally:
                temp.unlink()
            require([page.width,page.height]==cp[pid]["points"],"Native page frame mismatch")
            failures=replay_page(page,qs,config)
            controls,details=gate_diagnostic(refs,qs,failures)
            require(all(controls[k]==d["stages"][k] for k in ("D3","D4")),"Frozen stage replay mismatch")
            counts=Counter(signature(f) for f in failures)
            signatures.update(counts)
            for name,values in controls.items():
                totals.setdefault(name,Counter()).update(values)
                role_totals.setdefault(p["annotation_role"],{}).setdefault(name,Counter()).update(values)
            for r,detail in zip(refs,details,strict=True):
                causes[detail["diagnostic"]]+=1
                if detail["diagnostic"]=="D4_REMOVED_ALL_THRESHOLD_CANDIDATES":
                    loss_details.append({"page_id":pid,**detail})
                if detail["diagnostic"]=="D3_BELOW_THRESHOLD":
                    missing.append({"page_id":pid,**detail,"geometry":geometry_detail(page,r,qs)})
            records.append({"page_id":pid,"annotation_role":p["annotation_role"],"controls":controls,
                            "failure_signatures":dict(counts),"regions":details})
            print(json.dumps({"replayed_pages":len(records),"page_id":pid}),flush=True)
        path.unlink()
    require(seen==set(wanted),"Incomplete source replay")
    e=plan["expected"]
    require(len(records)==e["pages"] and sum(causes.values())==e["regions"],"Scope accounting mismatch")
    require(dict(causes)==prior["diagnostics"],"Prior loss counts mismatch")
    require(sum(signatures.values())==e["D3"] and signatures["PASS"]==e["D4"],"Predicate accounting mismatch")
    for stage in ("D3","D4"):
        require(totals[stage]["candidates"]==e[stage] and totals[stage]["covered"]==e[stage+"_covered"],"Prior totals mismatch")
    require(len(loss_details)==7 and len(missing)==1,"Loss detail count mismatch")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"prior_replay":"EXACT_CANDIDATE_AND_REGION_RECORDS",
            "scope":"EXPOSED_DEVELOPMENT_DRAFT_DIAGNOSTIC","controls":totals,"by_annotation_role":role_totals,
            "failure_signatures":signatures,"diagnostics":causes,"screening_losses":loss_details,"generation_misses":missing,
            "pages":records,"geometry_reference":"BLOCKED","semantic_reference":"BLOCKED","adoption":"BLOCKED",
            "independent_review":"PENDING","rights":"PENDING","detector_evaluation":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "default_changed":False,"rule_selected":False,
            "limitations":["Predicate removals are counterfactual diagnostics, not selected detector improvements.",
                           "Glyph-center inventory is conditioned on unapproved source geometry.",
                           "No precision or accepted recall; no independent reference review."]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("candidate_archive","source_archive","prior_archive","temporary_root"):
        p.add_argument(name,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    r=run(a.candidate_archive,a.source_archive,a.prior_archive,a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!="pages"},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
