"""Aggregate reference-conditioned diagnosis; never changes or selects detector rules."""
import argparse
from collections import Counter
from fractions import Fraction
import json
import math
from pathlib import Path

from verification.doclaynet_pilot import development_diagnostic as diagnostic
from verification.doclaynet_pilot.region_matching import box, intersect, iou, THRESHOLD
from verification.recall_first.generation import line_groups
from verification.recall_screening.screen import passes

FOLDER = diagnostic.FOLDER
PLAN = FOLDER / "failure_trace_plan.json"
BASELINE = FOLDER / "development_diagnostic_ci_evidence.json"


def gate_mask(feature, config):
    return frozenset(k for k,v in config.items() if k!="id" and not passes(feature,k,v))


def gate_summary(masks):
    if not masks or any(not m for m in masks):
        raise ValueError("Not a screening miss")
    return {"universal": sorted(set.intersection(*(set(m) for m in masks))),
            "singleton": sorted({next(iter(m)) for m in masks if len(m)==1}),
            "min_rejected": min(map(len,masks)),
            "unique_masks": sorted({"+".join(sorted(m)) for m in masks})}


def envelope(rects):
    return (min(b[0] for b in rects),min(b[1] for b in rects),
            max(b[2] for b in rects),max(b[3] for b in rects))


def iou_band(v):
    if not v:
        return "ZERO"
    if v<Fraction(1,4):
        return "LT_0.25"
    if v<Fraction(2,5):
        return "0.25_TO_LT_0.40"
    if v<THRESHOLD:
        return "0.40_TO_LT_0.50"
    return "GE_0.50"


def geometry(page, ref):
    touched=set()
    glyphs=[]
    for i,l in enumerate(page.lines):
        if intersect(ref,box(l.bbox)) is not None:
            touched.add(i)
        for g in l.features:
            b=box(g.bbox)
            x=(b[0]+b[2])/2
            y=(b[1]+b[3])/2
            if ref[0]<=x<=ref[2] and ref[1]<=y<=ref[3] and g.role!="space":
                glyphs.append(b)
    spans=[]
    for group in line_groups(page):
        positions=[j for j,i in enumerate(group) if i in touched]
        if positions and len(positions)==len(touched):
            spans.append(positions[-1]-positions[0]+1)
    return {"lines":len(touched),"glyphs":len(glyphs),
            "glyph_union_iou":iou(ref,envelope(glyphs)) if glyphs else Fraction(0),
            "min_span":min(spans) if spans else None}


class Trace:
    def __init__(self):
        self.counts=Counter()
        self.best=Counter()
        self.line_counts=Counter()
        self.glyph_iou=Counter()
        self.universal=Counter()
        self.singleton=Counter()
        self.minimum=Counter()
        self.mask_presence=Counter()

    def __call__(self,page,refs,candidates,features,config,scores):
        preds=tuple(map(box,candidates))
        masks=[gate_mask(f,config) for f in features]
        d3hits=d4hits=0
        for ref in map(box,refs):
            best=Fraction(0)
            qualifying=[]
            for j,p in enumerate(preds):
                v=iou(ref,p)
                if v>best:
                    best=v
                if v>=THRESHOLD:
                    qualifying.append(masks[j])
            self.counts["references"]+=1
            d3hits+=bool(qualifying)
            d4hits+=any(not m for m in qualifying)
            if not qualifying:
                self.counts["D3_no_hit"]+=1
                self.best[iou_band(best)]+=1
                g=geometry(page,ref)
                self.line_counts[str(g["lines"])]+=1
                self.glyph_iou[iou_band(g["glyph_union_iou"])]+=1
                self.counts["D3_zero_eligible_line_intersections"]+=not g["lines"]
                self.counts["D3_zero_eligible_glyph_centers"]+=not g["glyphs"]
                self.counts["D3_more_than_24_touched_lines"]+=g["lines"]>24
                self.counts["D3_minimum_touched_line_span_over_24"]+=(g["min_span"] or 0)>24
                self.counts["D3_reference_conditioned_glyph_envelope_ge_0.5"]+=g["glyph_union_iou"]>=THRESHOLD
            elif all(qualifying):
                self.counts["D4_additional_no_hit"]+=1
                s=gate_summary(qualifying)
                self.universal.update(s["universal"])
                self.singleton.update(s["singleton"])
                self.minimum[str(s["min_rejected"])]+=1
                self.mask_presence.update(s["unique_masks"])
        if (d3hits,d4hits)!=(scores["D3"]["covered"],scores["D4"]["covered"]):
            raise ValueError("Independent hit replay drift")
        self.counts["D3_independent_hits"]+=d3hits
        self.counts["D4_independent_hits"]+=d4hits
        self.counts["pages"]+=1

    def report(self):
        return {"counts":dict(self.counts),"D3_best_iou_bands":dict(self.best),
                "D3_touched_line_counts":dict(self.line_counts),
                "D3_reference_conditioned_glyph_envelope_iou_bands":dict(self.glyph_iou),
                "D4_universal_gate_rejection":dict(self.universal),
                "D4_single_gate_candidate_present":dict(self.singleton),
                "D4_minimum_rejected_gates":dict(self.minimum),
                "D4_gate_mask_reference_presence":dict(self.mask_presence)}


def run(root):
    plan=diagnostic.expansion.load(PLAN)
    expected=diagnostic.expansion.load(BASELINE)["summary"]
    trace=Trace()
    result=diagnostic.run(root,observer=trace)
    need=diagnostic.expansion.need
    need(result["diagnostic_status"]=="COMPLETE" and not result["failures"],"Partial replay")
    for stage in ("D3","D4"):
        for k,v in expected["results"][stage].items():
            actual=result["results"][stage][k]
            need(math.isclose(actual,v,rel_tol=1e-12,abs_tol=1e-12) if isinstance(v,float)
                 else actual==v,"Baseline metric drift: "+stage+"/"+k)
    need(result["config"]==expected["config"],"Config drift")
    for k in ("references","D3_independent_hits","D4_independent_hits","D3_no_hit","D4_additional_no_hit"):
        need(trace.counts[k]==plan["expected"][k],"Trace scope drift: "+k)
    need(trace.counts["pages"]==960,"Page coverage drift")
    return {"revision":plan["revision"],"plan_sha256":diagnostic.expansion.pin(PLAN),
            "baseline_replay":"PASS","trace":trace.report(),
            "limitations":["Independent per-region hit diagnostics, not a causal proof.",
                           "Reference-conditioned glyph envelope is an oracle, not detector output.",
                           "Single-gate presence is a static diagnostic, not a selected new configuration.",
                           "Native eligible glyphs only; no source annotation adjudication."],
            "formal_benchmark":"BLOCKED","rule_tuning":False,"default_changed":False,
            "holdout_access":False}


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
