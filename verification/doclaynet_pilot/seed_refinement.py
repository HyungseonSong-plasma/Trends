"""Refine only the previously added typed seed candidates, preserving all D4."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

from verification.doclaynet_pilot import development_diagnostic as diagnostic
from verification.doclaynet_pilot.region_matching import box, iou, THRESHOLD
from verification.doclaynet_pilot.screening_experiment import line_evidence, counts
from verification.doclaynet_pilot.failure_trace import gate_mask
from verification.recall_screening.screen import generate

FOLDER=diagnostic.FOLDER
PLAN=FOLDER/"seed_refinement_plan.json"
PRIOR=FOLDER/"screening_experiment_ci_evidence.json"
BASE=FOLDER/"development_diagnostic_ci_evidence.json"
ARMS=("D4","TYPED_SEED","SEED_DENSITY_8","SEED_DENSITY_16",
      "SEED_LINE_SUPPORT_HALF","SEED_LINE_SUPPORT_QUARTER","SEED_WINDOW_8",
      "SEED_WINDOW_12","SEED_DENSITY16_SUPPORT_QUARTER","SEED_DENSITY16_WINDOW12")


def filters(markers, nonspace, supported, lines):
    if not (0<supported<=lines and 0<markers<=nonspace):
        raise ValueError("Invalid typed seed statistics")
    density8=8*markers>=nonspace
    density16=16*markers>=nonspace
    quarter=4*supported>=lines
    return {a for a,ok in zip(ARMS[1:],
            (True,density8,density16,2*supported>=lines,quarter,lines<=8,
             lines<=12,density16 and quarter,density16 and lines<=12),strict=True) if ok}


def line_stats(line):
    roles=Counter(g.role for g in line.features if g.role!="space")
    return (roles["operator"]+roles["relation"],sum(roles.values()),
            int(line_evidence(line)[0]))


class Refinement:
    def __init__(self):
        self.totals={a:Counter() for a in ARMS}
        self.pages=0
        self.source_candidates=0

    def __call__(self,page,refs,candidates,features,config,scores):
        pool,keys,fs=generate(page)
        if tuple(k[1] for k in keys)!=candidates or tuple(fs)!=features:
            raise ValueError("Candidate identity drift")
        stats=tuple(line_stats(l) for l in page.lines)
        selected={a:set() for a in ARMS}
        for j,(key,f) in enumerate(zip(keys,fs,strict=True)):
            mask=gate_mask(f,config)
            if not mask:
                for s in selected.values():
                    s.add(j)
            elif mask=={"seed"}:
                owned=pool.items[key]["lines"]
                if len(owned)!=f.lines:
                    raise ValueError("Line identity drift")
                markers,nonspace,supported=map(sum,zip(*(stats[i] for i in owned),strict=True))
                if supported:
                    for a in filters(markers,nonspace,supported,len(owned)):
                        selected[a].add(j)
        for a,s in selected.items():
            if not selected["D4"]<=s<=selected["TYPED_SEED"]:
                raise ValueError("Candidate subset invariant")
        # Only now may reference annotations enter evaluation.
        pred=tuple(map(box,candidates))
        edges={}
        for i,r in enumerate(map(box,refs)):
            for j,p in enumerate(pred):
                v=iou(r,p)
                if v>=THRESHOLD:
                    edges[i,j]=v
        hits={a:{i for i,j in edges if j in s} for a,s in selected.items()}
        for a,s in selected.items():
            result=counts(len(refs),edges,s)
            if not hits["D4"]<=hits[a]<=hits["TYPED_SEED"]:
                raise ValueError("Independent hit subset drift")
            if a=="D4" and any(result[k]!=scores["D4"][k] for k in result):
                raise ValueError("D4 scoring drift")
            self.totals[a].update(result)
            self.totals[a]["typed_seed_hits_lost"]+=len(hits["TYPED_SEED"]-hits[a])
            if not refs:
                self.totals[a]["zero_annotation_page_candidates"]+=len(s)
        self.pages+=1
        self.source_candidates+=len(candidates)

    def report(self):
        base=self.totals["D4"]
        typed=self.totals["TYPED_SEED"]
        out={}
        for a,t in self.totals.items():
            if not base["matched"]<=t["matched"]<=typed["matched"]:
                raise ValueError("Matching monotonicity")
            out[a]={**t,"candidate_recall":t["matched"]/t["references"],
                    "candidate_reduction":1-t["candidates"]/self.source_candidates,
                    "additional_matches_vs_D4":t["matched"]-base["matched"],
                    "candidates_removed_vs_typed_seed":typed["candidates"]-t["candidates"]}
        pareto=[a for a,t in out.items() if not any(
            q["matched"]>=t["matched"] and q["candidates"]<=t["candidates"] and
            (q["matched"]>t["matched"] or q["candidates"]<t["candidates"])
            for q in out.values())]
        return out,pareto


def run(root):
    plan=diagnostic.expansion.load(PLAN)
    expected=diagnostic.expansion.load(BASE)["summary"]
    prior=diagnostic.expansion.load(PRIOR)["summary"]["results"]
    observer=Refinement()
    replay=diagnostic.run(root,observer=observer)
    need=diagnostic.expansion.need
    need(replay["diagnostic_status"]=="COMPLETE" and not replay["failures"],"Incomplete replay")
    for a in ("D3","D4"):
        for k,v in expected["results"][a].items():
            actual=replay["results"][a][k]
            need(math.isclose(actual,v,rel_tol=1e-12,abs_tol=1e-12) if isinstance(v,float)
                 else actual==v,"Baseline drift "+a+"/"+k)
    need(replay["config"]==expected["config"],"Configuration drift")
    need(observer.pages==960 and observer.source_candidates==809374,"Scope drift")
    out,pareto=observer.report()
    for a in ("D4","TYPED_SEED"):
        for k in ("references","candidates","matched","covered","zero_annotation_page_candidates"):
            need(out[a][k]==prior[a][k],"Prior experiment drift "+a+"/"+k)
    need(all(t["references"]==1284 for t in out.values()),"Reference scope drift")
    return {"revision":plan["revision"],"plan_sha256":diagnostic.expansion.pin(PLAN),
            "baseline_replay":"PASS","typed_seed_replay":"PASS","pages":observer.pages,
            "D3_candidates":observer.source_candidates,"results":out,"pareto_arms":pareto,
            "selected_configuration":None,"scope":"EXPOSED_DEVELOPMENT_ONLY",
            "formal_benchmark":"BLOCKED","independent_generalization":"NOT_EVALUATED",
            "classification_precision":"NOT_EVALUATED","scientific_accuracy":"NOT_EVALUATED",
            "default_changed":False,"holdout_access":False,"machine_learning":"DEFERRED"}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    r=run(a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,indent=2,sort_keys=True,allow_nan=False)
    print(json.dumps(r,sort_keys=True))


if __name__=="__main__":
    main()
