"""Bounded additive screening comparison on exposed development data only."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

from verification.doclaynet_pilot import development_diagnostic as diagnostic
from verification.doclaynet_pilot.region_matching import box, iou, matching, THRESHOLD
from verification.doclaynet_pilot.failure_trace import gate_mask
from verification.recall_screening.screen import generate

FOLDER=diagnostic.FOLDER
PLAN=FOLDER/"screening_experiment_plan.json"
BASE=FOLDER/"development_diagnostic_ci_evidence.json"
ARMS=("D4","EXTENDED_SEED_CONTROL","TYPED_SEED","WORDS2_CONTROL","TYPED_WORDS","TYPED_UNION")


def line_evidence(line):
    roles=Counter(g.role for g in line.features if g.role!="space")
    markers=roles["operator"]+roles["relation"]
    operands=roles["symbol"]+roles["digit"]
    return (line.words<=1 and operands>=2 and markers>=1,
            markers>=2 and 8*markers>=sum(roles.values()))


def accepted(f, mask, typed_seed, typed_words):
    if not mask:
        return frozenset(ARMS)
    result=set()
    if mask=={"seed"}:
        if f.extended or f.labels:
            result.add("EXTENDED_SEED_CONTROL")
        if typed_seed:
            result.update(("TYPED_SEED","TYPED_UNION"))
    if mask=={"mean_words"} and f.words<=2*f.lines:
        result.add("WORDS2_CONTROL")
        if typed_words:
            result.update(("TYPED_WORDS","TYPED_UNION"))
    return frozenset(result)


def counts(ref_count, edges, retained):
    eligible={(i,j):v for (i,j),v in edges.items() if j in retained}
    active={j:k for k,j in enumerate(sorted({j for i,j in eligible}))}
    pairs=matching({(i,active[j]):v for (i,j),v in eligible.items()},ref_count,len(active))
    return {"references":ref_count,"candidates":len(retained),"matched":len(pairs),
            "covered":len({i for i,j in eligible})}


class Experiment:
    def __init__(self):
        self.totals={a:Counter() for a in ARMS}
        self.pages=0
        self.source_candidates=0

    def __call__(self,page,refs,candidates,features,config,scores):
        # Rebuild the exact native ownership keys rather than infer membership from boxes.
        pool,keys,fs=generate(page)
        if tuple(k[1] for k in keys)!=candidates or tuple(fs)!=features:
            raise ValueError("Candidate identity replay drift")
        evidence=tuple(line_evidence(l) for l in page.lines)
        selections={a:set() for a in ARMS}
        for j,(key,f) in enumerate(zip(keys,fs,strict=True)):
            mask=gate_mask(f,config)
            seed=words=False
            if mask in ({"seed"},{"mean_words"}):
                owned=pool.items[key]["lines"]
                seed=any(evidence[i][0] for i in owned)
                words=any(evidence[i][1] for i in owned)
            for a in accepted(f,mask,seed,words):
                selections[a].add(j)
        baseline=selections["D4"]
        if any(not baseline<=s for s in selections.values()):
            raise ValueError("Baseline candidate loss")
        if selections["TYPED_UNION"] != selections["TYPED_SEED"] | selections["TYPED_WORDS"]:
            raise ValueError("Union drift")
        # No annotations were used to make selections.
        pred=tuple(map(box,candidates))
        edges={}
        for i,ref in enumerate(map(box,refs)):
            for j,p in enumerate(pred):
                v=iou(ref,p)
                if v>=THRESHOLD:
                    edges[i,j]=v
        current={}
        for a,s in selections.items():
            current[a]=counts(len(refs),edges,s)
        for k in ("references","candidates","matched","covered"):
            if current["D4"][k]!=scores["D4"][k]:
                raise ValueError("D4 scoring drift")
        for a,v in current.items():
            if v["matched"]<current["D4"]["matched"] or v["covered"]<current["D4"]["covered"]:
                raise ValueError("Baseline recall loss")
            if v["matched"]>scores["D3"]["matched"] or v["covered"]>scores["D3"]["covered"]:
                raise ValueError("D3 subset drift")
        for a,v in current.items():
            self.totals[a].update(v)
            if not refs:
                self.totals[a]["zero_annotation_page_candidates"]+=v["candidates"]
        self.source_candidates+=len(candidates)
        self.pages+=1

    def report(self):
        base=self.totals["D4"]
        result={}
        for a,t in self.totals.items():
            extra=t["candidates"]-base["candidates"]
            gain=t["covered"]-base["covered"]
            result[a]={**t,"candidate_recall":t["matched"]/t["references"],
                       "independent_hit_rate":t["covered"]/t["references"],
                       "candidate_reduction":1-t["candidates"]/self.source_candidates,
                       "additional_candidates":extra,"additional_independent_hits":gain,
                       "additional_matches":t["matched"]-base["matched"],
                       "additional_candidates_per_hit":extra/gain if gain else None}
        return result


def run(root):
    plan=diagnostic.expansion.load(PLAN)
    expected=diagnostic.expansion.load(BASE)["summary"]
    experiment=Experiment()
    result=diagnostic.run(root,observer=experiment)
    need=diagnostic.expansion.need
    need(result["diagnostic_status"]=="COMPLETE" and not result["failures"],"Incomplete replay")
    for a in ("D3","D4"):
        for k,v in expected["results"][a].items():
            actual=result["results"][a][k]
            need(math.isclose(actual,v,rel_tol=1e-12,abs_tol=1e-12) if isinstance(v,float)
                 else actual==v,"Baseline drift: "+a+"/"+k)
    need(result["config"]==expected["config"],"Frozen configuration drift")
    need(experiment.pages==960 and experiment.source_candidates==809374,"Scope drift")
    for a,t in experiment.totals.items():
        need(t["references"]==1284,"Reference coverage drift")
    return {"revision":plan["revision"],"plan_sha256":diagnostic.expansion.pin(PLAN),
            "baseline_replay":"PASS","pages":experiment.pages,"D3_candidates":experiment.source_candidates,
            "results":experiment.report(),"scope":"EXPOSED_DEVELOPMENT_ONLY",
            "selected_configuration":None,"formal_benchmark":"BLOCKED",
            "scientific_accuracy":"NOT_EVALUATED","classification_precision":"NOT_EVALUATED",
            "independent_generalization":"NOT_EVALUATED","region_coverage_experiment":"NOT_EVALUATED",
            "default_changed":False,"holdout_access":False,"machine_learning":"DEFERRED"}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    r=run(a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,indent=2,sort_keys=True,allow_nan=False)
    print(json.dumps(r,sort_keys=True))


if __name__=="__main__":
    main()
