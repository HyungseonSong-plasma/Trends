"""All previously held non-holdout PDFs; never acquire external PDF bytes."""
import argparse
import json
from collections import Counter,defaultdict
from dataclasses import replace
from pathlib import Path

from verification.local_corpus_review import preflight
from verification.reference_review import inputs
from verification.reference_localization import valid_box,iou
from verification.development_extension.cache import validate as validate_d1
from verification.generalization_check.cache import validate as validate_g1
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from verification.doclaynet_detector.runner import candidates
from verification.doclaynet_additive.runner import replay_features
from verification.doclaynet_bands.runner import new_candidates,evaluate
from verification.doclaynet_integrated.runner import combine,area_summary
from verification.doclaynet_fresh.runner import PLAN as FRESH_PLAN

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d22_full/full_corpus_plan.json"


def eligible_papers(plan):
    papers=plan["papers"]
    e=plan["expected"]
    require(len(papers)==len({r[0] for r in papers})==e["papers"],"Paper roster drift")
    require(sum(r[4] for r in papers)==e["all_pages"],"Total page count drift")
    held=[r for r in papers if r[3]=="holdout"]
    require({r[0] for r in held}=={"P008","P009"} and sum(r[4] for r in held)==e["holdout_pages"],"Holdout roster drift")
    active=[r for r in papers if r[3]!="holdout"]
    require(len(active)==e["development_regression_papers"] and sum(r[4] for r in active)==e["development_regression_pages"],"Active scope drift")
    require(all(r[3] in ("development","regression","generalization_check") for r in active),"Unexpected active role")
    return active


def references(plan):
    base=PLAN.parent.parent
    old,old_pages=inputs()
    d1=json.loads((base/"rev04e05z_d1/manifest.json").read_text())
    dp=json.loads((base/"rev04e05z_d1/reference_draft.json").read_text())["pages"]
    validate_d1(d1,dp)
    g1=json.loads((base/"rev04e05z_g1/manifest.json").read_text())
    gp=json.loads((base/"rev04e05z_g1/reference_draft.json").read_text())["pages"]
    validate_g1(g1,gp)
    active=eligible_papers(plan)
    by_id={r[0]:r for r in active}
    require([r[:2]+r[3:] for r in active[:7]]==old["papers"],"Original corpus manifest drift")
    require(active[7:10]==d1["papers"] and active[10:]==g1["papers"],"Extended corpus manifest drift")
    refs={}
    ids=set()
    for p in old_pages+dp+gp:
        key=(p["id"],p["page"])
        r=by_id[p["id"]]
        require(key not in refs and 1<=p["page"]<=r[4] and p["sha256"]==r[6],"Reference source identity drift")
        require(p["coverage"]["equation"] in ("COMPLETE","COMPLETE_DRAFT"),"Unexpected incomplete reference scope")
        rs=[{"region_id":o["object_id"],"bbox_1000":o["bbox"]} for o in p["objects"] if o["kind"]=="equation"]
        for q in rs:
            require(q["region_id"] not in ids and valid_box(q["bbox_1000"]),"Invalid reference geometry or identity")
            ids.add(q["region_id"])
        refs[key]={"points":p["visible_page_points"],"rotation":p["rotation"],"refs":rs}
    e=plan["expected"]
    require(len(refs)==e["annotated_pages"] and len(ids)==e["draft_equations"],"Annotated scope drift")
    return refs


def source_document(path,opaque_id,count):
    """Full-document source features; no reference annotations or selection."""
    from document.equation_detector import _lines,_LABEL,_WORD,_FUNCTIONS
    from document.equation_label_seeds import _detect_verified
    from document.equation_unicode_labels import _PATTERN
    from document.integrated_parser import IntegratedParser
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from verification.equation_residual_trace import page_context
    from verification.algorithm_search.search import Line,SourcePage
    from verification.algorithm_search.math_structure import features
    parser=IntegratedParser()
    inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
    raw=tuple(p for p,_,_ in inp)
    require(len(raw)==count,"Full document page count drift")
    doc,_,e=parser.parse("structure-"+opaque_id,"raw-"+opaque_id,raw,inp)
    conf=parser.configuration()
    snap=e.verify(doc,raw,conf,_snapshot=True)
    _,tables=_detect_verified(doc,raw,snap)
    require([p.number for p in raw]==list(range(1,count+1)),"Native page roster drift")
    for p,rec,sha in zip(raw,snap.pages,snap.manifest["page_sha256"],strict=True):
        x0,y0,x1,y1=p.geometry.cropbox
        w,h=x1-x0,y1-y0
        require(p.geometry.rotation==0 and w>0 and h>0,"Unsupported source geometry")
        lines=tuple(_lines(rec["detail"],w,h))
        blocked=page_context(doc,p,rec,sha,tables,lines)
        compact=[]
        for l in lines:
            label=_PATTERN.fullmatch(l.text.strip())
            suffix=_LABEL.search(l.text)
            text=l.text[:suffix.start()] if suffix else l.text
            val=label or suffix
            compact.append(Line(l.ref,l.bbox,frozenset(g.ref for g in l.glyphs),
                val[1].replace("∗","*") if val else None,bool(label),
                sum(x.casefold() not in _FUNCTIONS for x in _WORD.findall(text)),
                any(c in text for c in "=∑∫≤≥≠≈"),any(c in text for c in "=∑∫≤≥≠≈→↔√∂±×÷"),
                l.ref in blocked,features(l.glyphs)))
        gutter=rec["semantic"]["physical"]["segmentation"]["layout"]["gutter"]
        yield SourcePage(opaque_id,p.number,w,h,tuple(gutter) if gutter is not None else None,tuple(compact),(),())



def proposals(page,controls):
    # Generate once. Pool keys already carry sorted, unique native glyph references.
    from verification.recall_screening.screen import generate,passes
    from verification.reference_review import normalize
    pool,keys,fs=generate(page)
    require(len(keys)==len(fs),"Candidate feature count mismatch")
    qs=[]
    for i,(key,f) in enumerate(zip(keys,fs,strict=True)):
        refs,box=key
        line_refs=[page.lines[j].ref for j in pool.items[key]["lines"]]
        normal=normalize(box,page.width,page.height)
        kept=all(passes(f,k,v) for k,v in controls["D4"].items() if k!="id")
        qs.append({"candidate_id":digest(canonical([page.paper,i,normal,line_refs])),
                   "bbox_1000":normal,"line_refs":line_refs,"glyph_refs":list(refs),
                   "stages":["D3","D4"] if kept else ["D3"]})
    require(len({q["candidate_id"] for q in qs})==len(qs),"Duplicate candidate ID")
    existing={canonical([q["bbox_1000"],sorted(q["glyph_refs"])]) for q in qs}
    bands=new_candidates(page,controls["band"],existing)
    fused=combine(qs,fs,controls["D4"],controls["additive"],bands)
    return {"D3":qs,"D4":[q for q in fused if q["channel"]=="D4"],"INTEGRATED":fused}


def assess_page(page,controls,reference=None):
    stage_items=proposals(page,controls)
    result={"native_lines":len(page.lines),"native_glyphs":sum(len(l.glyphs) for l in page.lines),
            "page_points":[page.width,page.height],"annotation_status":"NOT_ANNOTATED" if reference is None else "COMPLETE_DRAFT",
            "stages":{},"channel_areas":area_summary(stage_items["INTEGRATED"])}
    for name,items in stage_items.items():
        stage={"candidates":len(items),"candidate_sha256":digest(canonical(items))}
        if reference is None:
            stage["evaluation"]="NOT_EVALUATED"
        else:
            require(reference["points"]==[page.width,page.height] and reference["rotation"]==0,"Reference frame drift")
            refs=reference["refs"]
            counts,owners=evaluate(refs,items)
            stage.update(evaluation="DRAFT_DIAGNOSTIC",annotations=len(refs),
                         covered=counts["covered"],matched=counts["matched"],matched_ids=sorted(counts["matched_ids"]))
            stage["unmatched_ids"]=sorted({r["region_id"] for r in refs}-counts["matched_ids"])
            assigned={i:j for j,i in owners.items()}
            stage["regions"]=[{"region_id":r["region_id"],
                               "best_iou":max((iou(r["bbox_1000"],q["bbox_1000"]) for q in items),default=0.0),
                               "matched_candidate_id":items[assigned[i]]["candidate_id"] if i in assigned else None}
                              for i,r in enumerate(refs)]
        result["stages"][name]=stage
    return result


def run(root):
    plan=json.loads(PLAN.read_text())
    active=eligible_papers(plan)
    preflight(root,{"papers":active})
    refs=references(plan)
    controls=json.loads(FRESH_PLAN.read_text())["controls"]
    pages=[]
    seen=set()
    totals=defaultdict(Counter)
    by_paper=defaultdict(lambda:defaultdict(Counter))
    for ident,name,version,role,count,size,sha in active:
        path=root/name
        for native in source_document(path,ident,count):
            key=(ident,native.page)
            require(key not in seen,"Duplicate page")
            seen.add(key)
            opaque=digest(canonical([ident,native.page,sha]))
            result=assess_page(replace(native,paper=opaque),controls,refs.get(key))
            row={"paper":ident,"page":native.page,"role":"regression" if role=="regression" else "development",
                 "pdf_sha256":sha,**result}
            pages.append(row)
            for stage,values in result["stages"].items():
                counts={"pages":1,"candidates":values["candidates"]}
                if values["evaluation"]=="DRAFT_DIAGNOSTIC":
                    counts.update(annotated_pages=1,annotated_candidates=values["candidates"],**{k:values[k] for k in ("annotations","covered","matched")})
                else:
                    counts.update(unannotated_pages=1,unannotated_candidates=values["candidates"])
                totals[stage].update(counts)
                by_paper[ident][stage].update(counts)
            print(json.dumps({"processed_pages":len(pages),"paper":ident,"page":native.page,"annotation_status":row["annotation_status"]}),flush=True)
        require(path.stat().st_size==size and digest(path.read_bytes())==sha,"PDF changed during local execution")
    expected={(r[0],n) for r in active for n in range(1,r[4]+1)}
    require(seen==expected and set(refs)<=seen,"Incomplete local page roster")
    e=plan["expected"]
    for t in totals.values():
        require(t["pages"]==e["development_regression_pages"] and t["annotated_pages"]==e["annotated_pages"] and t["unannotated_pages"]==e["unannotated_pages"] and t["annotations"]==e["draft_equations"],"Evaluation denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"scope":"EXPOSED_DEVELOPMENT_AND_REGRESSION",
            "controls":controls,"totals":totals,"by_paper":by_paper,"pages":pages,"holdout_access":False,
            "external_acquisition":False,"raw_pdf_export":False,"reference_review":"NOT_EVALUATED",
            "adoption":"BLOCKED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("existing_pdf_root",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    r=run(a.existing_pdf_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!="pages"},sort_keys=True))


if __name__=="__main__":
    main()
