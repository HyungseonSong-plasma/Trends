"""H02: shared-source region/structure fusion, evaluation only after generation."""
import argparse
from collections import Counter
from dataclasses import asdict
import gzip
import hashlib
import json
from pathlib import Path
import time

import pymupdf
from verification.reference_localization import match,iou
from verification.reference_review import normalize
from verification.generalization_check.cache import prepare_generalization
from verification.recall_screening.screen import generate,passes
from verification.native_primitives.real_structure_diagnostic import (
    pipeline,verify_refs,sha,load,need,G1,AUDIT,REFERENCE_SHA)
from verification.native_primitives.inventory import hash_native
from verification.native_primitives.information_fusion import fuse,verify
from document.native_geometry import center_inside

ROOT=Path(__file__).resolve().parents[1]
H01=ROOT/"rev04h/structure_diagnostic_ci_evidence.json"
VARIANTS=("D3","D4","GRAPH","UNION","STRUCTURE_SUPPORTED","MULTI_CHANNEL")


def record_hash(candidates):
    h=hashlib.sha256()
    for c in candidates:
        h.update(json.dumps(asdict(c),sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def candidates_for(candidates,variant):
    graph_channels={"RIGHT_COMPONENT","RELATION_COMPONENT","COMPOSITE","LABEL_ATTACHMENT"}
    if variant=="UNION":
        return candidates
    if variant=="GRAPH":
        return tuple(c for c in candidates if graph_channels.intersection(c.channels))
    if variant=="STRUCTURE_SUPPORTED":
        return tuple(c for c in candidates if c.structures or c.attachments)
    if variant=="MULTI_CHANNEL":
        # D4 is a subset of D3, never count it as independent evidence.
        return tuple(c for c in candidates if "D3" in c.channels and graph_channels.intersection(c.channels))
    # Match controls in exactly the original D3 key order, not union order.
    return tuple(sorted((c for c in candidates if variant in c.channels),
                        key=lambda c:int(next(x for x in c.origins if x.startswith("d3:")).split(":")[1])))


def evaluate(refs,candidates,page,inv):
    rows=[{"object_id":c.id,"bbox":normalize(c.bbox,page.width,page.height)} for c in candidates]
    m=match(refs,rows)
    by_id={c.id:c for c in candidates}
    matches={x["reference_id"]:x for x in m["matches"]}
    details=[]
    for ref in refs:
        box=tuple(v*s/1000 for v,s in zip(ref["bbox"],(page.width,page.height,page.width,page.height)))
        inside={g.ref for g in inv.glyphs if g.bbox and g.char and g.char.strip() and center_inside(box,g.bbox)}
        if rows:
            index=max(range(len(rows)),key=lambda i:(iou(ref["bbox"],rows[i]["bbox"]),-i))
            best=rows[index]
            best_iou=iou(ref["bbox"],best["bbox"])
        else:
            best=None
            best_iou=0.
        picked=matches.get(ref["object_id"])
        candidate=by_id[picked["candidate_id"]] if picked else by_id[best["object_id"]] if best else None
        detail={"reference_id":ref["object_id"],"matched":picked is not None,"max_iou":best_iou,
                "candidate_id":candidate.id if candidate else None,
                "candidate_bbox":normalize(candidate.bbox,page.width,page.height) if candidate else None,
                "draft_inside_nonspace":len(inside)}
        if candidate:
            # Exclude whitespace from contamination measurement without
            # changing candidate identity or candidate generation.
            nonspace={g.ref for g in inv.glyphs if g.char and g.char.strip()}
            owned=set(candidate.glyph_refs)&nonspace
            detail.update(inside_members=len(owned&inside),outside_members=len(owned-inside),
                          missing_members=len(inside-owned),stroke_refs=candidate.stroke_refs,
                          channels=candidate.channels,structures=len(candidate.structures),
                          attachments=len(candidate.attachments),crossing_structures=len(candidate.crossing_structures),
                          crossing_attachments=len(candidate.crossing_attachments),
                          group_size=candidate.group_size,status=candidate.status)
        details.append(detail)
    return {"references":len(refs),"matched":m["tp"],"candidates":len(candidates),
            "covered":sum(x["max_iou"]>=.5 for x in details),
            "unmatched":m["unmatched_references"],"details":details}


def run(root,archive):
    tick=time.perf_counter()
    need(pymupdf.VersionBind=="1.26.7","ENGINE_DRIFT")
    need(sha((G1/"reference_draft.json").read_bytes())==REFERENCE_SHA,"REFERENCE_DRIFT")
    historical=load(H01)
    prior={(r["paper"],r["page"]):r for r in historical["pages"]}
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
    active=None
    doc=None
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
            start=time.perf_counter()
            inv,graph,structures,labels=pipeline(doc[n-1])
            verify_refs(inv,graph,structures,labels)
            hashes=[hash_native(asdict(x)) for x in (inv,graph,structures,labels)]
            need(hashes==[prior[(ident,n)][k] for k in ("inventory_sha256","graph_sha256","structures_sha256","labels_sha256")],"H01_REPLAY_DRIFT")
            pool,keys,fs=generate(page)
            screened={i for i,f in enumerate(fs) if all(passes(f,k,v) for k,v in config.items() if k!="id")}
            candidates=fuse(page,inv,graph,structures,labels,pool,keys,screened)
            need(verify(candidates,inv,graph,structures,labels),"FUSION_INTEGRITY")
            digest=record_hash(candidates)
            # Same source, independent fusion execution, no reference access.
            replay=fuse(page,inv,graph,structures,labels,pool,keys,screened)
            need(record_hash(replay)==digest,"FUSION_REPLAY_DRIFT")
            del replay
            # Keep source-linked partial expression records machine-readable;
            # no article text, raw PDF, or source font bytes in the artifact.
            archive.write(json.dumps({"kind":"page_context","paper":ident,"page":n,
                "source_sha256":sources[ident][6],"inventory_sha256":hashes[0],
                "graph_sha256":hashes[1],"structures_sha256":hashes[2],"labels_sha256":hashes[3],
                "nodes":[asdict(x) for x in graph.nodes],"edges":[asdict(x) for x in graph.edges],
                "hypotheses":[asdict(x) for x in structures.hypotheses],
                "label_nodes":[{"id":x.id,"node_ids":x.node_ids,"glyph_refs":x.glyph_refs,
                                "bbox":x.bbox,"supporting_edges":x.supporting_edges} for x in labels.labels],
                "attachments":[asdict(x) for x in labels.attachments]},sort_keys=True,separators=(",",":"),allow_nan=False)+"\n")
            for c in candidates:
                archive.write(json.dumps({"kind":"partial_expression","paper":ident,"page":n,**asdict(c)},
                                         sort_keys=True,separators=(",",":"),allow_nan=False)+"\n")
            # References enter only after all generation and fusion replay.
            rs=refs[(ident,n)]
            results={}
            per_reference={r["object_id"]:{"reference_id":r["object_id"],"paper":ident,"page":n,
                                           "draft_label":r["label"],"draft_bbox":r["bbox"],"variants":{}} for r in rs}
            for variant in VARIANTS:
                subset=candidates_for(candidates,variant)
                result=evaluate(rs,subset,page,inv)
                summary={k:result[k] for k in ("references","matched","candidates","covered")}
                totals[variant].update(summary)
                misses[variant].extend(result["unmatched"])
                results[variant]=summary
                for d in result["details"]:
                    per_reference[d["reference_id"]]["variants"][variant]=d
            need(results["D3"]["candidates"]==len(keys) and results["D4"]["candidates"]==len(screened),"CONTROL_POOL_DRIFT")
            need(results["UNION"]["matched"]>=results["D3"]["matched"],"UNION_LOST_CONTROL")
            need(results["UNION"]["matched"]>=results["GRAPH"]["matched"],"UNION_LOST_GRAPH")
            for row in per_reference.values():
                region_rows.append(row)
                if row["reference_id"] in target:
                    target_rows.append(row)
                print("FUSION_REGION "+json.dumps(row,sort_keys=True),flush=True)
            groups={c.overlap_group:c.group_size for c in candidates}
            row={"paper":ident,"page":n,"source_sha256":sources[ident][6],"fusion_sha256":digest,
                 "results":results,"statuses":dict(Counter(c.status for c in candidates)),
                 "overlap_groups":len(groups),"largest_overlap_group":max(groups.values(),default=0),
                 "exact_multichannel":sum("D3" in c.channels and any(x not in ("D3","D4") for x in c.channels) for c in candidates),
                 "vector_backed":sum(bool(c.stroke_refs) for c in candidates),
                 "seconds":round(time.perf_counter()-start,3)}
            page_rows.append(row)
            print("FUSION_PAGE "+json.dumps(row,sort_keys=True),flush=True)
    finally:
        if doc is not None:
            doc.close()
    for variant in ("D3","D4"):
        need(all(totals[variant][k]==old["results"][variant][k] for k in ("references","matched","candidates")) and
             sorted(misses[variant])==old["unmatched"][variant],"FROZEN_CONTROL_DRIFT:"+variant)
    need(len(page_rows)==69 and len(region_rows)==172 and len(target_rows)==6,"DENOMINATOR_DRIFT")
    for src in sources.values():
        need(sha((root/src[1]).read_bytes())==src[6],"SOURCE_MUTATED")
    return {"revision":"REV-04H-02","status":"PASS","scope":"EXPOSED_INFORMATION_FUSION_DIAGNOSTIC",
            "pages":page_rows,"regions":region_rows,"prior_misses":target_rows,
            "results":{v:dict(totals[v]) for v in VARIANTS},"unmatched":{v:sorted(misses[v]) for v in VARIANTS},
            "regions_with_exact_membership_among_reported_candidates":{v:sum(
                x["variants"][v].get("outside_members")==0 and x["variants"][v].get("missing_members")==0 for x in region_rows) for v in VARIANTS},
            "reference_sha256":REFERENCE_SHA,"elapsed_seconds":time.perf_counter()-tick,
            "semantic_ast":"NOT_EVALUATED","precision":"NOT_EVALUATED","independent_review":"NOT_EVALUATED",
            "holdout":"NOT_EVALUATED","product_changed":False}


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
    print("FUSION_FINAL "+json.dumps({k:v for k,v in report.items() if k not in ("pages","regions","prior_misses")},sort_keys=True),flush=True)
