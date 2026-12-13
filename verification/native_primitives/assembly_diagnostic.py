"""H03 corpus comparison of local assembly channels and frozen D3/D4."""
import argparse
from collections import Counter
from dataclasses import asdict
import gzip
import json
from pathlib import Path
import time

import pymupdf
from document.native_geometry import center_inside
from verification.reference_localization import match,iou
from verification.reference_review import normalize
from verification.generalization_check.cache import prepare_generalization
from verification.recall_screening.screen import generate,passes
from verification.native_primitives.real_structure_diagnostic import pipeline,verify_refs,sha,load,need,G1,AUDIT,REFERENCE_SHA
from verification.native_primitives.inventory import hash_native
from verification.native_primitives.bounded_assembly import assemble,verify,Region,CHANNELS
from verification.native_primitives.fusion_diagnostic import record_hash,H01

ROOT=Path(__file__).resolve().parents[1]
H02=ROOT/"rev04h/information_fusion_ci_evidence.json"
VARIANTS=("D3","D4",*CHANNELS,"ASSEMBLY","D3_PLUS_ASSEMBLY","STRUCTURAL_ASSEMBLY")


def union(legacy,regions):
    # Preserve D3 ordering for the control and exact duplicate support.
    seen={(c.glyph_refs,c.stroke_refs,c.bbox) for c in legacy}
    return (*legacy,*(r for r in regions if (r.glyph_refs,r.stroke_refs,r.bbox) not in seen))


def assess(refs,candidates,page,inv):
    boxes=[{"object_id":c.id,"bbox":normalize(c.bbox,page.width,page.height)} for c in candidates]
    m=match(refs,boxes)
    index={c.id:c for c in candidates}
    assigned={a["reference_id"]:a["candidate_id"] for a in m["matches"]}
    nonspace={g.ref for g in inv.glyphs if g.char and g.char.strip()}
    details=[]
    for ref in refs:
        box=tuple(v*s/1000 for v,s in zip(ref["bbox"],(page.width,page.height,page.width,page.height)))
        inside={g.ref for g in inv.glyphs if g.ref in nonspace and g.bbox and center_inside(box,g.bbox)}
        best=max(boxes,key=lambda b:iou(ref["bbox"],b["bbox"]),default=None)
        best_iou=iou(ref["bbox"],best["bbox"]) if best else 0.
        selected=assigned.get(ref["object_id"],best["object_id"] if best else None)
        c=index.get(selected)
        row={"reference_id":ref["object_id"],"matched":ref["object_id"] in assigned,"max_iou":best_iou,
             "candidate_id":selected,"draft_inside_nonspace":len(inside)}
        if c:
            owned=set(c.glyph_refs)&nonspace
            row.update(inside_members=len(owned&inside),outside_members=len(owned-inside),
                       missing_members=len(inside-owned),channels=c.channels,stroke_refs=c.stroke_refs,
                       candidate_bbox=normalize(c.bbox,page.width,page.height))
        details.append(row)
    return {"references":len(refs),"matched":m["tp"],"candidates":len(candidates),
            "covered":sum(x["max_iou"]>=.5 for x in details),
            "unmatched":m["unmatched_references"],"details":details}


def run(root,archive):
    start=time.perf_counter()
    need(pymupdf.VersionBind=="1.26.7","ENGINE_DRIFT")
    need(sha((G1/"reference_draft.json").read_bytes())==REFERENCE_SHA,"REFERENCE_DRIFT")
    prior={(r["paper"],r["page"]):r for r in load(H01)["pages"]}
    h02=load(H02)
    old=load(AUDIT)
    config=load(G1/"result.json")["config"]
    pages,refs,pins,_=prepare_generalization(root)
    sources={r[0]:r for r in load(G1/"manifest.json")["papers"]}
    totals={v:Counter() for v in VARIANTS}
    misses={v:[] for v in VARIANTS}
    page_rows=[]
    region_rows=[]
    target=set(old["unmatched"]["D3"])
    target_rows=[]
    doc=None
    active=None
    try:
        for page in pages:
            ident,n=page.paper,page.page
            if ident!=active:
                if doc is not None:
                    doc.close()
                src=sources[ident]
                data=(root/src[1]).read_bytes()
                need(len(data)==src[5] and sha(data)==src[6],"SOURCE_DRIFT")
                doc=pymupdf.open(stream=data,filetype="pdf")
                active=ident
            tick=time.perf_counter()
            inv,graph,structures,labels=pipeline(doc[n-1])
            verify_refs(inv,graph,structures,labels)
            hashes=[hash_native(asdict(x)) for x in (inv,graph,structures,labels)]
            need(hashes==[prior[(ident,n)][k] for k in ("inventory_sha256","graph_sha256","structures_sha256","labels_sha256")],"H01_REPLAY_DRIFT")
            new=assemble(page,inv,graph,structures,labels)
            need(verify(new,inv,graph),"ASSEMBLY_SUPPORT_DRIFT")
            digest=record_hash(new)
            need(digest==record_hash(assemble(page,inv,graph,structures,labels)),"ASSEMBLY_REPLAY_DRIFT")
            pool,keys,fs=generate(page)
            legacy=tuple(Region("d3:"+str(i),key[0],(),key[1],("D3",),("d3:"+str(i),),()) for i,key in enumerate(keys))
            screened=tuple(c for c,f in zip(legacy,fs,strict=True) if all(passes(f,k,v) for k,v in config.items() if k!="id"))
            variants={"D3":legacy,"D4":screened,
                      **{v:tuple(c for c in new if v in c.channels) for v in CHANNELS},
                      "ASSEMBLY":new,"D3_PLUS_ASSEMBLY":union(legacy,new),
                      "STRUCTURAL_ASSEMBLY":tuple(c for c in new if set(c.channels)&{"FRACTION","SCRIPT","LABEL","MULTILINE"})}
            # Persist all new source-linked alternatives; native hashes resolve
            # node identities against H01, no article text in the archive.
            archive.write(json.dumps({"kind":"page_context","paper":ident,"page":n,
                "source_sha256":sources[ident][6],"inventory_sha256":hashes[0],
                "graph_sha256":hashes[1],"structures_sha256":hashes[2],"labels_sha256":hashes[3],
                "nodes":[asdict(x) for x in graph.nodes],"edges":[asdict(x) for x in graph.edges],
                "hypotheses":[asdict(x) for x in structures.hypotheses],
                "labels":[{"id":x.id,"node_ids":x.node_ids,"glyph_refs":x.glyph_refs,"bbox":x.bbox} for x in labels.labels],
                "attachments":[asdict(x) for x in labels.attachments]},sort_keys=True,separators=(",",":"),allow_nan=False)+"\n")
            for c in new:
                archive.write(json.dumps({"kind":"region_hypothesis","paper":ident,"page":n,**asdict(c)},
                                         sort_keys=True,separators=(",",":"),allow_nan=False)+"\n")
            # Only after generation and replay consult draft boxes.
            rs=refs[(ident,n)]
            rows={r["object_id"]:{"reference_id":r["object_id"],"paper":ident,"page":n,
                                  "draft_bbox":r["bbox"],"draft_label":r["label"],"variants":{}} for r in rs}
            results={}
            for v,cs in variants.items():
                result=assess(rs,cs,page,inv)
                summary={k:result[k] for k in ("references","matched","candidates","covered")}
                totals[v].update(summary)
                misses[v].extend(result["unmatched"])
                results[v]=summary
                for d in result["details"]:
                    rows[d["reference_id"]]["variants"][v]=d
            need(results["D3_PLUS_ASSEMBLY"]["matched"]>=results["D3"]["matched"],"ADDITIVE_CONTROL_LOSS")
            for row in rows.values():
                region_rows.append(row)
                if row["reference_id"] in target:
                    target_rows.append(row)
                print("ASSEMBLY_REGION "+json.dumps(row,sort_keys=True),flush=True)
            row={"paper":ident,"page":n,"source_sha256":sources[ident][6],
                 "assembly_sha256":digest,"results":results,"unique_new_candidates":len(new),
                 "vector_backed":sum(bool(c.stroke_refs) for c in new),
                 "seconds":round(time.perf_counter()-tick,3)}
            page_rows.append(row)
            print("ASSEMBLY_PAGE "+json.dumps(row,sort_keys=True),flush=True)
    finally:
        if doc is not None:
            doc.close()
    for v in ("D3","D4"):
        need(all(totals[v][k]==old["results"][v][k] for k in ("references","matched","candidates")) and
             sorted(misses[v])==old["unmatched"][v],"FROZEN_CONTROL_DRIFT:"+v)
    need(len(page_rows)==69 and len(region_rows)==172 and len(target_rows)==6,"DENOMINATOR_DRIFT")
    for src in sources.values():
        need(sha((root/src[1]).read_bytes())==src[6],"SOURCE_MUTATED")
    return {"revision":"REV-04H-03","status":"PASS","scope":"EXPOSED_BOUNDED_ASSEMBLY_DIAGNOSTIC",
            "pages":page_rows,"regions":region_rows,"prior_misses":target_rows,
            "results":{v:dict(totals[v]) for v in VARIANTS},"unmatched":{v:sorted(misses[v]) for v in VARIANTS},
            "exact_membership_among_reported_candidates":{v:sum(
                x["variants"][v].get("outside_members")==0 and x["variants"][v].get("missing_members")==0 for x in region_rows) for v in VARIANTS},
            "recovered_prior_misses":{v:sorted(target-set(misses[v])) for v in VARIANTS},
            "h02_historical_results":h02["results"],"reference_sha256":REFERENCE_SHA,
            "elapsed_seconds":time.perf_counter()-start,"semantic_ast":"NOT_EVALUATED",
            "precision":"NOT_EVALUATED","independent_review":"NOT_EVALUATED","holdout":"NOT_EVALUATED","product_changed":False}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_root",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--archive",type=Path,required=True)
    args=parser.parse_args()
    with gzip.open(args.archive,"wt",encoding="utf-8",newline="\n") as archive:
        report=run(args.pdf_root,archive)
    report["archive_sha256"]=sha(args.archive.read_bytes())
    args.output.write_text(json.dumps(report,indent=2,sort_keys=True,ensure_ascii=True),encoding="utf-8")
    print("ASSEMBLY_FINAL "+json.dumps({k:v for k,v in report.items() if k not in ("pages","regions","prior_misses")},sort_keys=True),flush=True)
