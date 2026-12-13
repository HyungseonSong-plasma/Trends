"""Frozen page graph matrix; draft references applied only after proposal generation."""
import argparse,json
from collections import Counter
from hashlib import sha256
from pathlib import Path
import pymupdf
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from math_engine.observation_graph import build,proposals
from math_engine.source import canonical,digest,require
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers,references
from verification.page_ir_matrix import GROUPS
from verification.reference_localization import match
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d42_local/spatial_plan.json"

def inputs(prior):
    plan=json.loads(PLAN.read_text())
    require(sha256(prior.read_bytes()).hexdigest()==plan["prior_sha256"],"Prior evidence drift")
    data=json.loads(prior.read_text())
    corpus=json.loads(CORPUS.read_text())
    papers=eligible_papers(corpus)
    old={(p["paper"],p["page"]):p for p in data["pages"]}
    require(data["complete"] and set(old)=={(r[0],n) for r in papers for n in range(1,r[4]+1)},"Prior roster drift")
    ref=references(corpus)
    root=Path(__file__).resolve().parent.parent
    ctx=digest([PLAN.read_bytes().hex(),Path(__file__).read_bytes().hex(),(root/"reader/spatial_observation_bridge.py").read_bytes().hex(),(root/"math_engine/observation_graph.py").read_bytes().hex(),pymupdf.VersionBind,plan["prior_sha256"]])
    return plan,papers,old,ref,ctx

def assess(page,sha,plan,old,ref):
    bundle=integrate(page,sha)
    inp=bridge(bundle,plan["rules"])
    require(inp.bundle_id==old["bundle_sha256"],"Bundle replay drift")
    graph=build(inp,plan["rules"])
    qs=proposals(inp,graph)
    c=Counter(nodes=len(graph["nodes"]),active_nodes=len(graph["active_nodes"]),edges=len(graph["edges"]),candidates=len(qs))
    c.update("edge_"+k for k,_,_ in graph["edges"])
    c.update("node_"+n.kind for n in inp.observations)
    c.update("active_"+n.kind for n in inp.observations if n.active)
    require(c["node_TRACE"]==old["counts"]["all_trace"] and c["node_RAW"]==old["counts"]["all_raw"] and c["node_PATH"]==old["counts"]["all_paths"] and c["node_IMAGE"]==old["counts"]["retained_images"],"Graph source inventory drift")
    if (old["paper"],old["page"]) in (("P001",1),("P002",1),("P006",1),("P013",9),("P015",4)):
        require(graph==build(inp,plan["rules"]) and qs==proposals(inp,graph),"Graph deterministic replay drift")
        c["repeat_checked"]=1
    row={"counts":dict(c),"bundle_sha256":inp.bundle_id,"graph_sha256":digest(graph),"proposal_sha256":digest(qs)}
    if ref is not None:
        require(ref["points"]==[inp.width,inp.height] and ref["rotation"]==0,"Reference frame drift")
        rs=[{"object_id":r["region_id"],"bbox":r["bbox_1000"]} for r in ref["refs"]]
        result=match(rs,qs)
        row["draft"]={"reference_count":len(rs),"matched":result["tp"],"unmatched_reference_ids":result["unmatched_references"]}
    return row

def validate(row,old,ref,ctx):
    require(row["context"]==ctx and row["bundle_sha256"]==old["bundle_sha256"] and (row["paper"],row["page"],row["pdf_sha256"])==(old["paper"],old["page"],old["pdf_sha256"]),"Checkpoint identity drift")
    require(("draft" in row)==(ref is not None),"Reference status drift")
    if ref is not None:
        ids={r["region_id"] for r in ref["refs"]}
        d=row["draft"]
        require(d["reference_count"]==len(ids) and set(d["unmatched_reference_ids"])<=ids and d["matched"]+len(d["unmatched_reference_ids"])==len(ids),"Matching accounting drift")

def run(root,prior,out,group,limit):
    plan,papers,old,refs,ctx=inputs(prior)
    out.mkdir(parents=True,exist_ok=True)
    added=0
    for ident,name,version,role,count,size,sha in papers:
        if ident not in GROUPS[group]:continue
        path=root/name
        require(path.stat().st_size==size and sha256(path.read_bytes()).hexdigest()==sha,"PDF drift")
        with pymupdf.open(path) as doc:
            require(len(doc)==count,"Page count drift")
            for page in doc:
                n=page.number+1
                k=(ident,n)
                dest=out/f"{ident}-{n:04d}.json"
                if dest.exists():
                    validate(json.loads(dest.read_text()),old[k],refs.get(k),ctx)
                    continue
                if added>=limit:break
                row={"context":ctx,"paper":ident,"page":n,"pdf_sha256":sha,**assess(page,sha,plan,old[k],refs.get(k))}
                validate(row,old[k],refs.get(k),ctx)
                tmp=dest.with_suffix(".tmp")
                tmp.write_bytes(canonical(row))
                tmp.replace(dest)
                added+=1
        require(sha256(path.read_bytes()).hexdigest()==sha,"PDF changed")
        if added>=limit:break
    print(json.dumps({"group":group,"new_pages":added,"checkpoints":len(list(out.glob("*.json")))}),flush=True)

def merge(prior,out,report):
    plan,papers,old,refs,ctx=inputs(prior)
    rows=[]
    for p in sorted(out.glob("*.json")):
        row=json.loads(p.read_text())
        k=(row["paper"],row["page"])
        require(k in old and p.name==f"{k[0]}-{k[1]:04d}.json","Unknown checkpoint")
        validate(row,old[k],refs.get(k),ctx)
        rows.append(row)
    totals=Counter()
    groups={}
    for g,ids in GROUPS.items():
        c=Counter()
        for row in rows:
            if row["paper"] not in ids:continue
            c["pages"]+=1
            c.update(row["counts"])
            if "draft" in row:
                c["annotated_pages"]+=1
                c["annotated_candidates"]+=row["counts"]["candidates"]
                c["draft_references"]+=row["draft"]["reference_count"]
                c["draft_matched"]+=row["draft"]["matched"]
        groups[g]=dict(c)
        totals.update(c)
    require(len({(r["paper"],r["page"]) for r in rows})==len(rows),"Duplicate pages")
    result={"revision":plan["revision"],"complete":len(rows)==316,"context":ctx,"totals":dict(totals),"groups":groups,
            "legacy_comparator":{"annotated_pages":102,"draft_references":241,"draft_matched":241,"candidates":19928,"source":"R1D27 selected profile 27, recorded baseline, not rerun"},
            "page_evidence_sha256":digest(rows),"pages":rows,"structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED",
            "adoption":"BLOCKED","final_holdout":"NOT_EVALUATED","external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}
    with report.open("x") as f:json.dump(result,f,sort_keys=True,separators=(",",":"))
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("prior",type=Path)
    p.add_argument("checkpoints",type=Path)
    p.add_argument("--group",choices=GROUPS)
    p.add_argument("--limit",type=int,default=12)
    p.add_argument("--merge",type=Path)
    a=p.parse_args()
    if a.merge:merge(a.prior,a.checkpoints,a.merge)
    else:run(a.root,a.prior,a.checkpoints,a.group,a.limit)

if __name__=="__main__":main()
