"""REV-04H-01 exposed real-page structure diagnostic; not a detector or AST."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import time

import pymupdf
from reader.pdf_reader import PDFReader
from document.native_geometry import center_inside
from verification.native_primitives.inventory import build,verify,hash_native
from verification.native_primitives.spatial_graph import from_inventory
from verification.native_primitives.structure_hypotheses import compose
from verification.native_primitives.equation_labels import infer

ROOT=Path(__file__).resolve().parents[1]
G1=ROOT/"rev04e05z_g1"
PRIOR=ROOT/"rev04e05z_r1b/result.json"
AUDIT=ROOT/"rev04e05z_r1/audit_result.json"
REFERENCE_SHA="6b08337b7b602c626d1a9b3019ad74c0d545a6f7c7fe1d242f4be1eb4d15ceb0"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def pipeline(page):
    w,h=page.cropbox.width,page.cropbox.height
    detail=PDFReader._detail(page)
    drawings=page.get_drawings()
    inv=build(detail,drawings,w,h)
    need(verify(inv,detail,drawings,w,h),"INVENTORY_DRIFT")
    graph=from_inventory(inv,w,h)
    structures=compose(graph)
    labels=infer(inv,graph,structures)
    return inv,graph,structures,labels


def verify_refs(inv,graph,structures,labels):
    glyphs={g.ref for g in inv.glyphs}
    nodes={n.id:n for n in graph.nodes}
    need(len(nodes)==len(graph.nodes),"DUPLICATE_NODE")
    run_refs=[ref for n in graph.nodes if n.kind=="SYMBOL_RUN" for ref in n.refs]
    need(len(run_refs)==len(set(run_refs)) and set(run_refs)=={g.ref for g in inv.glyphs if not g.reasons},
         "RUN_PARTITION_DRIFT")
    need(set(run_refs)<=glyphs,"UNRESOLVED_GLYPH")
    for n in graph.nodes:
        if n.kind=="HORIZONTAL_STROKE":
            for path,index in n.refs:
                need(0<=path<len(inv.vectors) and 0<=index<len(inv.vectors[path].kinds)
                     and inv.vectors[path].kinds[index]=="l","UNRESOLVED_STROKE")
        else:
            need(n.kind=="SYMBOL_RUN","UNKNOWN_NODE_KIND")
    edges={(e.kind,e.source,e.target) for e in graph.edges}
    need(len(edges)==len(graph.edges) and all(a in nodes and b in nodes for _,a,b in edges),"EDGE_DRIFT")
    hs={h.id:h for h in structures.hypotheses}
    need(len(hs)==len(structures.hypotheses),"DUPLICATE_HYPOTHESIS")
    for h in hs.values():
        ids=[n for _,n in h.roles]
        need(all(n in nodes for n in ids) and set(h.supporting_edges)<=edges,"HYPOTHESIS_DRIFT")
        expected=tuple(sorted((nodes[n].kind,r) for n in ids for r in nodes[n].refs))
        need(expected==h.primitive_refs,"HYPOTHESIS_SUPPORT_DRIFT")
    ls={l.id:l for l in labels.labels}
    need(len(ls)==len(labels.labels),"DUPLICATE_LABEL")
    for l in ls.values():
        need(all(n in nodes for n in l.node_ids) and tuple(r for n in l.node_ids for r in nodes[n].refs)==l.glyph_refs
             and set(l.supporting_edges)<=edges,"LABEL_SUPPORT_DRIFT")
    for a in labels.attachments:
        need(a.label_id in ls and all(n in nodes for n in a.anchor_node_ids),"ATTACHMENT_DRIFT")
        expected=(a.anchor_id,) if a.anchor_kind=="RUN" else tuple(n for _,n in hs[a.anchor_id].roles)
        need(a.anchor_node_ids==expected,"ANCHOR_SUPPORT_DRIFT")
    return set(run_refs)


def reference_metrics(obj,w,h,inv,graph,structures,labels,run_refs):
    # Reference data enters ONLY this evaluation stage, never pipeline().
    box=tuple(v*s/1000 for v,s in zip(obj["bbox"],(w,h,w,h)))
    inside={g.ref for g in inv.glyphs if g.bbox and g.char and g.char.strip() and center_inside(box,g.bbox)}
    usable={g.ref for g in inv.glyphs if g.ref in inside and not g.reasons}
    full=set()
    touching=set()
    for n in graph.nodes:
        if n.kind=="SYMBOL_RUN":
            members=set(n.refs)
            if members&inside:
                touching.add(n.id)
            if members and members<=inside:
                full.add(n.id)
        elif n.kind=="HORIZONTAL_STROKE":
            l,y,r,_=n.bbox
            if box[1]<=y<=box[3] and l<box[2] and r>box[0]:
                touching.add(n.id)
                if box[0]<=l and r<=box[2]:
                    full.add(n.id)
    internal_edges=Counter()
    cross_edges=Counter()
    for e in graph.edges:
        members={e.source,e.target}
        if members<=full:
            internal_edges[e.kind]+=1
        elif members&touching:
            cross_edges[e.kind]+=1
    internal_h=Counter()
    cross_h=Counter()
    for h0 in structures.hypotheses:
        members={n for _,n in h0.roles}
        if members<=full:
            internal_h[h0.kind]+=1
        elif members&touching:
            cross_h[h0.kind]+=1
    label_inside=[l for l in labels.labels if set(l.node_ids)<=full]
    expected=obj.get("label")
    exact_labels={l.id for l in label_inside if expected is not None and l.text=="("+str(expected)+")"}
    exact_attached=sum(a.label_id in exact_labels and set(a.anchor_node_ids)<=full for a in labels.attachments)
    return {"reference_id":obj["object_id"],"draft_label":expected,"draft_bbox":obj["bbox"],
            "raw_inside_nonspace":len(inside),"usable_inside":len(usable),
            "usable_in_graph":len(usable&run_refs),"excluded_inside":len(inside-usable),
            "fully_contained_nodes":len(full),"boundary_crossing_nodes":len(touching-full),
            "internal_edges":dict(internal_edges),"boundary_crossing_edges":dict(cross_edges),
            "internal_hypotheses":dict(internal_h),"boundary_crossing_hypotheses":dict(cross_h),
            "internal_lexical_labels":len(label_inside),
            "exact_draft_label_candidates":len(exact_labels) if expected is not None else None,
            "internal_exact_label_attachments":exact_attached if expected is not None else None}


def run(root):
    start=time.perf_counter()
    need(pymupdf.VersionBind=="1.26.7","ENGINE_DRIFT")
    need(sha((G1/"reference_draft.json").read_bytes())==REFERENCE_SHA,"REFERENCE_DRIFT")
    references=load(G1/"reference_draft.json")["pages"]
    refmap={(r["id"],r["page"]):r for r in references}
    need(len(references)==len(refmap)==69,"REFERENCE_PAGE_DRIFT")
    need(sum(len(r["objects"]) for r in references)==172,"REFERENCE_DENOMINATOR_DRIFT")
    prior=load(PRIOR)
    history={(x["paper"],x["page"]):x["sha256"] for x in prior["page_inventory_sha256"]}
    targets={a["reference_id"]:a for a in load(AUDIT)["audit_summary"] if a["stage"]=="GENERATION"}
    need(len(targets)==6,"HISTORICAL_MISS_DRIFT")
    pages=[]
    regions=[]
    misses=[]
    for ident,name,version,role,n,size,want_sha in load(G1/"manifest.json")["papers"]:
        data=(root/name).read_bytes()
        need(role=="generalization_check" and len(data)==size and sha(data)==want_sha,"SOURCE_DRIFT:"+ident)
        with pymupdf.open(stream=data,filetype="pdf") as doc,pymupdf.open(stream=data,filetype="pdf") as repeat:
            need(len(doc)==len(repeat)==n,"PAGE_COUNT_DRIFT")
            for i in range(n):
                tick=time.perf_counter()
                p=doc[i]
                inv,graph,structures,labels=pipeline(p)
                refs=verify_refs(inv,graph,structures,labels)
                hashes=[hash_native(asdict(x)) for x in (inv,graph,structures,labels)]
                other=pipeline(repeat[i])
                other_hashes=[hash_native(asdict(x)) for x in other]
                need(hashes==other_hashes,"REPLAY_DRIFT:"+ident+":"+str(i+1))
                need(hashes[0]==history[(ident,i+1)],"HISTORICAL_INVENTORY_DRIFT:"+ident+":"+str(i+1))
                need(graph.inventory_sha256==hashes[0] and structures.graph_sha256==hashes[1]
                     and labels.structure_sha256==hashes[2],"GRAPH_PROVENANCE_DRIFT")
                # Full-page inference and independent replay are complete.
                # Only now read the pre-existing draft boxes for this page.
                ref=refmap[(ident,i+1)]
                need(ref["sha256"]==want_sha and ref["rotation"]==p.rotation==0
                     and tuple(ref["visible_page_points"])==(p.cropbox.width,p.cropbox.height),"REFERENCE_FRAME_DRIFT")
                for obj in ref["objects"]:
                    need(obj["kind"]=="equation","REFERENCE_KIND_DRIFT")
                    row=reference_metrics(obj,p.cropbox.width,p.cropbox.height,inv,graph,structures,labels,refs)
                    row.update(paper=ident,page=i+1)
                    need(row["usable_in_graph"]==row["usable_inside"],"REGION_SUPPORT_DRIFT")
                    regions.append(row)
                    if obj["object_id"] in targets:
                        t=targets[obj["object_id"]]
                        need(row["draft_bbox"]==t["reference_bbox"] and
                             row["raw_inside_nonspace"]==t["geometry"]["raw_inside_nonspace"] and
                             row["usable_inside"]==t["geometry"]["retained_inside_nonspace"],"MISS_SUPPORT_DRIFT")
                        misses.append(row)
                    print("STRUCTURE_REGION "+json.dumps(row,sort_keys=True),flush=True)
                row={"paper":ident,"page":i+1,"source_sha256":want_sha,"inventory_sha256":hashes[0],
                     "graph_sha256":hashes[1],"structures_sha256":hashes[2],"labels_sha256":hashes[3],
                     "raw_chars":len(inv.glyphs),"usable_glyphs":len(refs),"nodes":dict(Counter(n.kind for n in graph.nodes)),
                     "edges":dict(Counter(e.kind for e in graph.edges)),
                     "hypotheses":dict(Counter(h.kind for h in structures.hypotheses)),
                     "labels":len(labels.labels),"attachments":len(labels.attachments),
                     "unsupported_vector_items":graph.unsupported_vector_items,
                     "seconds":round(time.perf_counter()-tick,3),"status":"PASS"}
                pages.append(row)
                print("STRUCTURE_PAGE "+json.dumps(row,sort_keys=True),flush=True)
        need(sha((root/name).read_bytes())==want_sha,"SOURCE_MUTATED")
    need(len(pages)==69 and len(regions)==172 and len(misses)==6 and sum(x["usable_inside"] for x in misses)==208,"FINAL_DENOMINATOR_DRIFT")
    totals={k:sum(p[k] for p in pages) for k in ("raw_chars","usable_glyphs","labels","attachments","unsupported_vector_items")}
    for key in ("nodes","edges","hypotheses"):
        c=Counter()
        for p in pages:
            c.update(p[key])
        totals[key]=dict(c)
    return {"revision":"REV-04H-01","status":"PASS","scope":"EXPOSED_DRAFT_REGION_STRUCTURE_DIAGNOSTIC_ONLY",
            "pages":pages,"regions":regions,"prior_generation_misses":misses,
            "totals":totals,"pages_verified":69,"draft_regions":172,"misses_reported":6,
            "regions_with_internal_hypotheses":sum(bool(x["internal_hypotheses"]) for x in regions),
            "regions_with_boundary_crossing_hypotheses":sum(bool(x["boundary_crossing_hypotheses"]) for x in regions),
            "labelled_draft_regions":sum(x["draft_label"] is not None for x in regions),
            "regions_with_exact_lexical_label":sum(bool(x["exact_draft_label_candidates"]) for x in regions),
            "regions_with_internal_label_attachment":sum(bool(x["internal_exact_label_attachments"]) for x in regions),
            "elapsed_seconds":time.perf_counter()-start,"reference_sha256":REFERENCE_SHA,
            "region_detection_recall":"NOT_EVALUATED","precision":"NOT_EVALUATED","ast_correctness":"NOT_EVALUATED",
            "independent_annotation_review":"NOT_EVALUATED","holdout":"NOT_EVALUATED","product_changed":False}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_root",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    result=run(args.pdf_root)
    args.output.write_text(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=True),encoding="utf-8")
    print("STRUCTURE_FINAL "+json.dumps({k:v for k,v in result.items() if k not in ("pages","regions")},sort_keys=True),flush=True)
