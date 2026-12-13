"""Resumable fixed-profile corpus replay and base-layout integration."""
import argparse,json,time,zipfile
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import pymupdf
from math_engine.source import canonical,digest,require
from math_engine.evidence_fusion import FusionIndex
from math_engine.side_order_evidence import improve,native_pairs
from math_engine.observation_graph import build,proposals as spatial_proposals
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from execution.triage_matrix import inputs as legacy_inputs
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers,source_document,proposals

from verification.local_proposal_recovery import additions
from verification.local_recovery_screening import select_additions,union
from verification.local_candidate_triage import features,rank,conflict_masks,retain
from verification.doclaynet_bands.runner import evaluate
from verification.page_ir_matrix import GROUPS
from verification.spatial_graph_matrix import PLAN as SPATIAL
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d46_local/matrix_plan.json"

def file_sha(p):return sha256(p.read_bytes()).hexdigest()
def checkpoint(path,ctx,row):
    require(not path.exists(),"Checkpoint already exists")
    tmp=path.with_suffix(".tmp")
    tmp.write_bytes(canonical({"context":ctx,"row_sha256":digest(row),"row":row}))
    tmp.replace(path)
def read_checkpoint(path,ctx,key,sha):
    raw=path.read_bytes()
    x=json.loads(raw);r=x["row"]
    require(canonical(x)==raw and x["context"]==ctx and x["row_sha256"]==digest(r),"Checkpoint integrity drift")
    require((r["paper"],r["page"])==key and r["pdf_sha256"]==sha,"Checkpoint identity drift")
    return r

def fixed_profile(page,qs):
    fs=features(page,qs)
    gate=sum(1<<i for i,f in enumerate(fs) if f.gate)
    mask=conflict_masks(qs,fs,[.9],[.5])[.9,.5]
    kept,links=retain(rank(fs,"evidence"),gate,mask)
    require(kept.bit_count()+len(links)==gate.bit_count(),"Triage accounting")
    return kept,links,gate

def draft_metrics(ref,selected):
    if ref is None:return {"annotation_status":"NOT_ANNOTATED","evaluation":"NOT_EVALUATED"}
    counts,_=evaluate(ref["refs"],selected)
    return {"annotation_status":"COMPLETE_DRAFT","evaluation":"DRAFT_DIAGNOSTIC","references":len(ref["refs"]),"matched":counts["matched"],"covered":counts["covered"],"matched_ids":sorted(counts["matched_ids"])}

def setup(root,original,recovery,triage,spatial):
    plan=json.loads(PLAN.read_text())
    for k,p in (("original",original),("recovery",recovery),("triage",triage),("spatial",spatial)):
        require(file_sha(p)==plan["inputs"][k],"Pinned input drift: "+k)
    _,_,refs,prior,old,controls,profile,_=legacy_inputs(recovery,original)
    corpus=json.loads(CORPUS.read_text())
    papers=eligible_papers(corpus)
    graph_prior={(p["paper"],p["page"]):p for p in json.loads(spatial.read_text())["pages"]}
    require(set(prior)==set(graph_prior),"Graph page roster drift")
    frozen={}
    with zipfile.ZipFile(triage) as z:
        s=json.loads(z.read("summary.json"))
        require(s["selected"]["config"]==plan["profile"],"Frozen profile drift")
        for k in refs:
            names=[p for p in z.namelist() if p.endswith(f"/{k[0]}-{k[1]:04d}.json")]
            require(len(names)==1,"Frozen annotation roster drift")
            x=json.loads(z.read(names[0]));row=x["row"]
            require(x["context_sha256"]==s["context_sha256"] and x["row_sha256"]==digest(row),"Frozen triage row drift")
            frozen[k]=row
    src=Path(__file__).resolve().parent.parent
    code={str(p.relative_to(src)):file_sha(p) for d in ("math_engine","reader","document","verification","execution") for p in (src/d).rglob("*.py")}
    ctx=digest((plan,pymupdf.VersionBind,code))
    root.mkdir(parents=True,exist_ok=True)
    for s in ("triage","layout"):(root/s).mkdir(exist_ok=True)
    return papers,refs,prior,old,controls,profile,graph_prior,frozen,ctx

def triage_page(page,key,sha,ref,prior,old,controls,profile,frozen):
    page=replace(page,paper=digest([key[0],key[1],sha]))
    base=proposals(page,controls)
    require(all(digest(v)==old["stages"][k]["candidate_sha256"] for k,v in base.items()),"R1D22 pool drift")
    qs,_=union(base["INTEGRATED"],select_additions(page,additions(page,controls,base),profile))
    require(digest(qs)==prior["candidate_sha256"] and len(qs)==prior["candidates"],"R1D26 pool drift")
    kept,links,gate=fixed_profile(page,qs)
    if frozen is not None:
        t=frozen["trials"][27]
        require(frozen["candidate_ids"]==[q["candidate_id"] for q in qs] and t["kept_mask"]==hex(kept) and t["links"]==links,"R1D27 mask drift")
    selected=[q for i,q in enumerate(qs) if kept>>i&1]
    if ref is not None:require(ref["points"]==[page.width,page.height] and ref["rotation"]==0,"Reference frame drift")
    draft=draft_metrics(ref,selected)
    if frozen is not None:require(draft["matched_ids"]==t["matched_ids"] and draft["matched"]==t["matched"],"R1D27 match drift")
    return {"paper":key[0],"page":key[1],"pdf_sha256":sha,"pool_sha256":digest(qs),"pool_count":len(qs),"retained_count":len(selected),"gated_out":len(qs)-gate.bit_count(),"suppressed":len(links),"mask":hex(kept),"suppression_sha256":digest(links),"retained":selected,"draft":draft}

def layout_page(page,sha,t,old):
    rules=json.loads(SPATIAL.read_text())["rules"]
    bundle=integrate(page,sha)
    inp=bridge(bundle,rules)
    graph=build(inp,rules)
    require(inp.bundle_id==old["bundle_sha256"] and digest(graph)==old["graph_sha256"] and digest(spatial_proposals(inp,graph))==old["proposal_sha256"],"Graph replay drift")
    index=FusionIndex(inp,graph)
    raw={"R:"+g.id:g for g in bundle.raw}
    pairs=native_pairs(raw)
    counts=Counter()
    rows=[]
    for q in t["retained"]:
        fused=index.fuse(q["candidate_id"],q["bbox_1000"],q["glyph_refs"])
        require(tuple(fused["bbox_1000"])==tuple(q["bbox_1000"]) and set(fused["source_glyph_refs"])=={tuple(r) for r in q["glyph_refs"]},"Candidate membership drift")
        out=improve(fused,raw,pairs)
        c=out["result"]["counts"]
        require(c["raw_leaves"]==len(q["glyph_refs"]) and c["source_leaves"]==c["structured_leaves"]+c["residual_leaves"],"Layout partition drift")
        counts.update(c)
        counts["candidates"]+=1
        counts["with_layout"]+=bool(c["layout_nodes"])
        counts["with_nesting"]+=bool(c["nested_edges"])
        counts["boundary_edges"]+=fused["counts"]["boundary_edges"]
        counts["projected_edges"]+=fused["counts"]["projected_edges"]
        counts["rollbacks"]+=out["rollback"]
        counts["ast_blocked"]+=1
        rows.append({"candidate_id":q["candidate_id"],"fused_sha256":digest(fused),"layout_sha256":digest(out),"counts":c})
    require(counts["candidates"]==t["retained_count"],"Incomplete candidate roster")
    return {"paper":t["paper"],"page":t["page"],"pdf_sha256":sha,"triage_sha256":digest(t),"bundle_sha256":inp.bundle_id,"graph_sha256":digest(graph),"counts":dict(counts),"candidate_evidence_sha256":digest(rows),"candidates":rows}

def run(args):
    papers,refs,prior,old,controls,profile,spatial,frozen,ctx=setup(args.checkpoints,args.original,args.recovery,args.triage,args.spatial)
    start=time.monotonic();added=0
    target=args.checkpoints/args.stage
    for ident,name,version,role,count,size,sha in papers:
        if ident not in GROUPS[args.group]:continue
        path=args.root/name
        require(path.stat().st_size==size and file_sha(path)==sha,"PDF drift")
        wanted=[]
        for n in range(1,count+1):
            k=(ident,n);fn=f"{ident}-{n:04d}.json"
            if (target/fn).exists():
                read_checkpoint(target/fn,ctx,k,sha)
            elif args.stage=="triage" or (args.checkpoints/"triage"/fn).exists():
                wanted.append(n)
        if not wanted:continue
        if args.stage=="triage":
            pages=source_document(path,ident,count)
        else:
            doc=pymupdf.open(path)
            pages=(doc[n-1] for n in wanted)
        try:
            for p in pages:
                n=p.page if args.stage=="triage" else p.number+1
                if n not in wanted:continue
                if added>=args.limit or time.monotonic()-start>=args.seconds:return
                key=(ident,n);fn=f"{ident}-{n:04d}.json"
                if args.stage=="triage":
                    r=triage_page(p,key,sha,refs.get(key),prior[key],old[key],controls,profile,frozen.get(key))
                else:
                    t=read_checkpoint(args.checkpoints/"triage"/fn,ctx,key,sha)
                    r=layout_page(p,sha,t,spatial[key])
                require(file_sha(path)==sha,"PDF changed")
                checkpoint(target/fn,ctx,r)
                added+=1
                print(json.dumps({"stage":args.stage,"group":args.group,"page":key,"new":added,"seconds":round(time.monotonic()-start,2)}),flush=True)
                if added>=args.limit or time.monotonic()-start>=args.seconds:return
        finally:
            if args.stage=="layout":doc.close()

def merge(args):
    papers,refs,prior,old,controls,profile,spatial,frozen,ctx=setup(args.checkpoints,args.original,args.recovery,args.triage,args.spatial)
    total=Counter();groups={};rows=[]
    for group,ids in GROUPS.items():
        c=Counter()
        for ident,name,version,role,count,size,sha in papers:
            if ident not in ids:continue
            for n in range(1,count+1):
                fn=f"{ident}-{n:04d}.json";key=(ident,n)
                tp=args.checkpoints/"triage"/fn;lp=args.checkpoints/"layout"/fn
                if not tp.exists():
                    require(not lp.exists(),"Layout without triage")
                    continue
                t=read_checkpoint(tp,ctx,key,sha)
                require(t["pool_count"]==t["retained_count"]+t["gated_out"]+t["suppressed"],"Triage partition drift")
                c.update(triage_pages=1,pool=t["pool_count"],retained=t["retained_count"],gated_out=t["gated_out"],suppressed=t["suppressed"])
                d=t["draft"]
                if key in refs:c.update(annotated_pages=1,draft_references=d["references"],draft_matched=d["matched"],annotated_retained=t["retained_count"])
                else:require(d["evaluation"]=="NOT_EVALUATED","Unannotated scored");c["unannotated_pages"]+=1
                row={k:v for k,v in t.items() if k!="retained"}
                if lp.exists():
                    l=read_checkpoint(lp,ctx,key,sha)
                    require(l["triage_sha256"]==digest(t) and l["counts"].get("candidates",0)==t["retained_count"],"Layout roster drift")
                    c["layout_pages"]+=1
                    c.update({"layout_"+k:v for k,v in l["counts"].items()})
                    row["layout"]={k:v for k,v in l.items() if k!="candidates"}
                rows.append(row)
        groups[group]=dict(c);total.update(c)
    result={"revision":"R1D46-INTEGRATED-MATRIX","context":ctx,"totals":dict(total),"groups":groups,"pages":rows,"triage_complete":total["triage_pages"]==316,"base_layout_complete":total["layout_pages"]==316,"packed_forest_integration":"NOT_EVALUATED","semantic_ast":"BLOCKED","structure_accuracy":"NOT_EVALUATED","independent_review":"NOT_EVALUATED","adoption":"BLOCKED","default_changed":False}
    with args.merge.open("xb") as f:f.write(canonical(result))
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","original","recovery","triage","spatial","checkpoints"):p.add_argument(k,type=Path)
    p.add_argument("--group",choices=GROUPS)
    p.add_argument("--stage",choices=("triage","layout"),default="triage")
    p.add_argument("--limit",type=int,default=4)
    p.add_argument("--seconds",type=int,default=25)
    p.add_argument("--merge",type=Path)
    a=p.parse_args()
    if a.merge:merge(a)
    else:require(a.group is not None,"Group required");run(a)
if __name__=="__main__":main()
