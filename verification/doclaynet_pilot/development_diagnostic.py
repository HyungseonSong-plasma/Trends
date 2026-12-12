"""Owner-approved development diagnostic; no raw source or coordinates exported."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq
from document.equation_detector import _lines, _LABEL, _WORD, _FUNCTIONS
from document.equation_unicode_labels import _PATTERN
from document.equation_label_seeds import _detect_verified
from document.integrated_parser import IntegratedParser
from reader.pdf_reader import PDFReader, horizontal_fragments
from verification.equation_residual_trace import page_context
from verification.algorithm_search.search import Line, SourcePage
from verification.algorithm_search.math_structure import features
from verification.recall_screening.screen import generate, passes
from verification.doclaynet_pilot import expansion
from verification.doclaynet_pilot.region_matching import box, area, intersect, matching, THRESHOLD

FOLDER = expansion.FOLDER
PLAN = FOLDER / "development_diagnostic_plan.json"
EVIDENCE = FOLDER / "expansion_artifact_inspection.json"
SUMMARY = FOLDER / "expansion_ci_log_evidence.json"


def sweep_union(rects):
    """Exact rectangle union with a coordinate-compressed segment tree."""
    rects = set(rects)
    if not rects:
        return Fraction(0)
    ys = sorted({y for b in rects for y in (b[1], b[3])})
    index = {y:i for i,y in enumerate(ys)}
    events = defaultdict(list)
    for x0,y0,x1,y1 in rects:
        events[x0].append((index[y0], index[y1], 1))
        events[x1].append((index[y0], index[y1], -1))
    n = len(ys)-1
    count, length = [0]*(4*n+4), [Fraction(0)]*(4*n+4)
    def update(k, left, right, lo, hi, delta):
        if lo<=left and right<=hi:
            count[k]+=delta
        else:
            mid=(left+right)//2
            if lo<mid:
                update(k*2,left,mid,lo,hi,delta)
            if hi>mid:
                update(k*2+1,mid,right,lo,hi,delta)
        if count[k]:
            length[k]=ys[right]-ys[left]
        elif right-left==1:
            length[k]=Fraction(0)
        else:
            length[k]=length[k*2]+length[k*2+1]
    total=Fraction(0)
    prev=min(events)
    for x in sorted(events):
        total+=(x-prev)*length[1]
        for lo,hi,d in events[x]:
            update(1,0,n,lo,hi,d)
        prev=x
    return total


def assess(refs, preds, w, h):
    a,b=list(map(box,refs)),list(map(box,preds))
    edges, intersections = {}, []
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            c=intersect(x,y)
            if c is None:
                continue
            intersections.append(c)
            v=area(c)/(area(x)+area(y)-area(c))
            if v>=THRESHOLD:
                edges[i,j]=v
    active={j:k for k,j in enumerate(sorted({j for i,j in edges}))}
    pairs=matching({(i,active[j]):v for (i,j),v in edges.items()},len(a),len(active))
    scale=Fraction(str(w))*Fraction(str(h))
    return {"references":len(a),"candidates":len(b),"matched":len(pairs),
            "covered":len({i for i,j in edges}),
            "ref_area":float(sweep_union(a)/scale),
            "pred_area":float(sweep_union(b)/scale),
            "intersection_area":float(sweep_union(intersections)/scale)}


def prepare(path, ident, frame):
    """Same native-line and table-context features as frozen G1; no gold inputs."""
    parser=IntegratedParser()
    inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
    raw=tuple(p for p,_,_ in inp)
    expansion.need(len(raw)==1,"Source page count drift")
    doc,_,e=parser.parse("structure-"+ident,"raw-"+ident,raw,inp)
    snap=e.verify(doc,raw,parser.configuration(),_snapshot=True)
    _,tables=_detect_verified(doc,raw,snap)
    p,rec,s=raw[0],snap.pages[0],snap.manifest["page_sha256"][0]
    x0,y0,x1,y1=p.geometry.cropbox
    w,h=x1-x0,y1-y0
    expansion.need(p.geometry.rotation==0 and abs(w-frame["width"])<1e-6
                   and abs(h-frame["height"])<1e-6,"Reader frame drift")
    lines=tuple(_lines(rec["detail"],w,h))
    blocked=page_context(doc,p,rec,s,tables,lines)
    compact=[]
    for l in lines:
        label=_PATTERN.fullmatch(l.text.strip())
        suffix=_LABEL.search(l.text)
        text=l.text[:suffix.start()] if suffix else l.text
        val=label or suffix
        compact.append(Line(l.ref,l.bbox,frozenset(g.ref for g in l.glyphs),
            val[1].replace("∗","*") if val else None,bool(label),
            sum(x.casefold() not in _FUNCTIONS for x in _WORD.findall(text)),
            any(c in text for c in "=∑∫≤≥≠≈"),
            any(c in text for c in "=∑∫≤≥≠≈→↔√∂±×÷"),
            l.ref in blocked,features(l.glyphs)))
    gutter=rec["semantic"]["physical"]["segmentation"]["layout"]["gutter"]
    return SourcePage(ident,p.number,w,h,tuple(gutter) if gutter is not None else None,
                      tuple(compact),(),())


def run(root, *, observer=None):
    plan=expansion.load(PLAN)
    expansion.need(plan["approval"]=="290ccd29085323ba947da3df5b43183328b52731","Approval drift")
    config=plan["controls"]["D4"]
    original=expansion.load(FOLDER.parent/"rev04e05z_d4"/"result.json")
    expansion.need(config==original["selected"]["config"],"Frozen D4 drift")
    report=expansion.run(root)
    evidence=expansion.load(EVIDENCE)
    expected=expansion.load(SUMMARY)["summary"]
    expansion.need({k:v for k,v in report.items() if k!="records"}==expected,"Expansion summary drift")
    payload=json.dumps(report,indent=2,sort_keys=True,allow_nan=False).encode()
    amendment=expansion.load(FOLDER/"diagnostic_replay_amendment.json")
    pins=amendment["reference_hashes"]
    stable=json.loads(payload)
    metrics=[]
    for record in stable["records"]:
        raster=record.get("raster_alignment")
        m={}
        if raster:
            for k in ("correlation","mae"):
                v=raster.pop(k)
                m[k]=None if v is None else round(v,6)
        metrics.append([record["row_index"],m])
    def canonical_hash(obj):
        return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    replay={"raw_sha256":hashlib.sha256(payload).hexdigest(),
            "stable_sha256":canonical_hash(stable),"raster6_sha256":canonical_hash(metrics)}
    replay["raw_exact"]=replay["raw_sha256"]==evidence["expansion_json_sha256"]
    replay["stable_exact"]=replay["stable_sha256"]==pins["canonical_without_raster_correlation_mae"]
    replay["raster6_exact"]=replay["raster6_sha256"]==pins["raster_metrics_rounded_6_decimal"]
    print(json.dumps({"expansion_replay_components":replay},sort_keys=True),flush=True)
    expansion.need(replay["stable_exact"] and replay["raster6_exact"],"Full expansion component replay drift")
    pool={p["row_index"]:p for p in report["records"] if p["provisional_coordinate_pool"]}
    expansion.need(hashlib.sha256(json.dumps(sorted(pool),separators=(",",":")).encode()).hexdigest()
                   =="cafb7ba9b77212522d98017a857ba15005662ad4b28834ef9b9691918cb77058","Pool identity drift")
    totals={k:Counter() for k in ("D3","D4")}
    failures=[]
    evaluated=0
    index=0
    for batch in pq.ParquetFile(root/"science.parquet").iter_batches(batch_size=8,columns=["pdf"]):
        for row in batch.to_pylist():
            i=index
            index+=1
            if i not in pool:
                continue
            p=pool[i]
            path=root/"page.pdf"
            try:
                expansion.need(hashlib.sha256(row["pdf"]).hexdigest()==p["pdf_sha256"],"PDF drift")
                path.write_bytes(row["pdf"])
                page=prepare(path,"external-"+str(i),p["pdf_frame"])
                _,keys,fs=generate(page)
                candidates=[k[1] for k in keys]
                retained=[q for q,f in zip(candidates,fs,strict=True)
                          if all(passes(f,k,v) for k,v in config.items() if k!="id")]
                # Gold enters only after all candidate generation/screening is complete.
                refs=[b["pdf_bbox_pt"] for b in p["formula_boxes"]]
                scores={k:assess(refs,qs,page.width,page.height)
                        for k,qs in (("D3",candidates),("D4",retained))}
                for k in ("matched","covered","candidates"):
                    expansion.need(scores["D4"][k]<=scores["D3"][k],"Subset invariant")
                if observer is not None:
                    observer(page, tuple(refs), tuple(candidates), tuple(fs), dict(config), scores)
                for k,v in scores.items():
                    totals[k].update(v)
                    if not refs:
                        totals[k]["zero_annotation_page_candidates"]+=v["candidates"]
                evaluated+=1
            except Exception as exc:
                # Never emit exception messages that might contain source text.
                failures.append({"row_index":i,"error_type":type(exc).__name__})
            finally:
                path.unlink(missing_ok=True)
            if (evaluated+len(failures))%50==0:
                print(json.dumps({"processed":evaluated+len(failures),"failures":len(failures)}),flush=True)
    expansion.need(index==964 and evaluated+len(failures)==960,"Scope drift")
    def metrics(t):
        return {**t,
                "candidate_recall":t["matched"]/t["references"] if t["references"] else None,
                "independent_hit_rate":t["covered"]/t["references"] if t["references"] else None,
                "reference_area_coverage":t["intersection_area"]/t["ref_area"] if t["ref_area"] else None,
                "prediction_area_coverage":t["intersection_area"]/t["pred_area"] if t["pred_area"] else None}
    full=evaluated==960 and totals["D3"]["references"]==1284 and totals["D4"]["references"]==1284
    return {"revision":plan["revision"],"scope":"DEVELOPMENT_ONLY_SOURCE_ANNOTATION_AGREEMENT",
            "plan_sha256":expansion.pin(PLAN),"expansion_replay":"PASS","expansion_replay_components":replay,"config":config,
            "expected_pages":960,"expected_regions":1284,"evaluated_pages":evaluated,
            "failures":failures,"diagnostic_status":"COMPLETE" if full else "PARTIAL",
            "results":{k:metrics(v) for k,v in totals.items()},
            "candidate_reduction":1-totals["D4"]["candidates"]/totals["D3"]["candidates"]
                if totals["D3"]["candidates"] else None,
            "classification_precision":"NOT_EVALUATED","formal_benchmark":"BLOCKED",
            "scientific_accuracy":"NOT_EVALUATED","equation_group_evaluation":"NOT_EVALUATED",
            "independent_annotation_review":"PENDING","rights_review":"PENDING",
            "holdout_access":False,"rule_tuning":False,"default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=run(a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,indent=2,sort_keys=True,allow_nan=False)
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    main()
