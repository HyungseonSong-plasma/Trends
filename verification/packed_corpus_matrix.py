"""Resume packed matrix from immutable R1D46 checkpoints."""
import argparse,json,time
from collections import Counter
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import pymupdf
from math_engine.source import canonical,digest,require
from math_engine.forest_composition import restore
from math_engine.packed_matrix import pack_typed
from math_engine.evidence_fusion import FusionIndex
from math_engine.side_order_evidence import improve,native_pairs
from math_engine.observation_graph import build,proposals
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.spatial_graph_matrix import PLAN as SPATIAL
from verification.page_ir_matrix import GROUPS
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d46_fix03_local/packed_matrix_plan.json"

def sha(p):return sha256(p.read_bytes()).hexdigest()
def write(path,ctx,row):
    require(not path.exists(),"Existing checkpoint")
    tmp=path.with_suffix(".tmp")
    tmp.write_bytes(canonical({"context":ctx,"sha256":digest(row),"row":row}))
    tmp.replace(path)
def read(path,ctx,key):
    x=json.loads(path.read_bytes());r=x["row"]
    require(canonical(x)==path.read_bytes() and x["context"]==ctx and x["sha256"]==digest(r) and (r["paper"],r["page"])==key,"Checkpoint drift")
    return r
def load(z,name,context=None):
    raw=z.read(name);x=json.loads(raw);r=x["row"]
    require(canonical(x)==raw and digest(r)==x.get("row_sha256",x.get("sha256")),"Input checkpoint drift")
    if context is not None:require(x["context"]==context,"Input context drift")
    return r

def augment(rec,delta,expected):
    # restore validates the exact serialized typed graph and forest.
    f=rec["forest"]
    combined={**rec,"forest":{**f,"alternatives":f["alternatives"]+delta}}
    g,new=restore(combined)
    require(new.id==expected and combined["forest"]["alternatives"][:len(f["alternatives"])]==f["alternatives"],"Refinement delta drift")
    return g,new

def summarize(pack,c):
    f=pack["factors"]
    c.update(candidates=1,source_leaves=pack["source_leaves"],original_alternatives=len(pack["original_root_sets"]),root_hypotheses=len(pack["roots"]),components=len(f["components"]),local_choices=f["local_choice_count"],search_states=f["search_states"],ast_blocked=1)
    c["with_roots"]+=bool(pack["roots"])
    c["factor_"+f["status"]]+=1
    c["ambiguous_components"]+=sum(len(x["choices"])>1 for x in f["components"])
    if f["combination_count"] is not None:
        c["known_combination_sum"]+=f["combination_count"]
        c["multiple_combinations"]+=f["combination_count"]>1
    c.update("component_"+x["status"] for x in f["components"])
    return {"forest_id":pack["forest_id"],"graph_id":pack["graph_id"],"packed_sha256":digest(pack),"roots":len(pack["roots"]),"original_alternatives":len(pack["original_root_sets"]),"status":f["status"],"combination_count":f["combination_count"],"source_leaves":pack["source_leaves"]}

def run_page(key,prior,src,ctx,args,cp,rb,sl):
    ident,n=key;fn=f"{ident}-{n:04d}.json"
    t=load(cp,"triage/"+fn,args.matrix_context)
    l=load(cp,"layout/"+fn,args.matrix_context)
    require(digest(t)==l["triage_sha256"] and digest(l["candidates"])==l["candidate_evidence_sha256"]==prior["layout"]["candidate_evidence_sha256"],"Prior candidate evidence drift")
    require({k:v for k,v in t.items() if k!="retained"}=={k:v for k,v in prior.items() if k!="layout"},"Prior triage drift")
    path=args.root/src[1];pdf=src[6]
    require(path.stat().st_size==src[5] and sha(path)==pdf==prior["pdf_sha256"],"PDF identity drift")
    rollback={};slots={}
    if l["counts"].get("rollbacks"):
        rr=load(rb,fn);ss=load(sl,fn)
        require((rr["paper"],rr["page"],rr["pdf_sha256"])==(ident,n,pdf) and (ss["paper"],ss["page"])==key,"Refinement page drift")
        rollback={x["candidate_id"]:x for x in rr["records"]}
        slots={x["candidate_id"]:x for x in ss["records"]}
        require(len(rollback)==len(slots)==l["counts"]["rollbacks"] and rollback.keys()==slots.keys(),"Refinement roster drift")
    c=Counter();rows=[];seen=set()
    rules=json.loads(SPATIAL.read_text())["rules"]
    with pymupdf.open(path) as doc:
        bundle=integrate(doc[n-1],pdf)
        inp=bridge(bundle,rules);g=build(inp,rules)
        require(inp.bundle_id==l["bundle_sha256"] and digest(g)==l["graph_sha256"]==prior["layout"]["graph_sha256"],"Graph drift")
        index=FusionIndex(inp,g)
        raw={"R:"+x.id:x for x in bundle.raw};pairs=native_pairs(raw)
        for q,old in zip(t["retained"],l["candidates"],strict=True):
            cid=q["candidate_id"]
            require(cid==old["candidate_id"] and cid not in seen,"Candidate roster drift")
            seen.add(cid)
            fused=index.fuse(cid,q["bbox_1000"],q["glyph_refs"])
            out=improve(fused,raw,pairs)
            require(digest(fused)==old["fused_sha256"] and digest(out)==old["layout_sha256"] and out["result"]["counts"]==old["counts"],"Base layout replay drift")
            require(out["rollback"]==(cid in rollback),"Rollback dispatch drift")
            graph,forest=out["result"]["graph"],out["result"]["forest"]
            if cid in rollback:
                r,s=rollback[cid],slots[cid]
                require(r["prior_result_sha256"]==digest(out) and r["prior_forest_sha256"]==forest.id and r["prior_graph_sha256"]==graph.id,"Rollback base drift")
                rg,rf=restore(r)
                require(rf.id==s["prior_forest_sha256"] and rg.id==s["graph_sha256"] and tuple(a.alternative_id for a in rf.alternatives)==tuple(s["prior_alternative_ids"]),"Slot delta identity drift")
                require(rf.alternatives[:len(forest.alternatives)]==forest.alternatives and rf.universe==forest.universe and set(graph.relations)<=set(rg.relations),"Rollback overwrites original")
                graph,forest=augment(r,s["new_alternatives"],s["final_forest_sha256"])
                c["rollback_integrated"]+=1
                c["slot_alternatives"]+=len(s["new_alternatives"])
                c["attempt_alternatives"]+=len(r["novel_alternative_ids"])
            packed=pack_typed(graph,forest)
            row=summarize(packed,c)
            require(row["source_leaves"]==old["counts"]["source_leaves"],"Source leaf drift")
            rows.append({"candidate_id":cid,**row})
    require(sha(path)==pdf and len(seen)==prior["retained_count"] and rollback.keys()<=seen,"Page roster drift")
    return {"paper":ident,"page":n,"pdf_sha256":pdf,"base_candidate_evidence_sha256":l["candidate_evidence_sha256"],"counts":dict(c),"candidates":rows}

def operator_cohort(scope,role,output,ctx):
    roles={(p["paper"],p["page"]):p for p in role["pages"] if p["cohort"]=="scope"}
    total=Counter();rows=[]
    for p in scope["pages"]:
        q=roles[(p["paper"],p["page"])]
        c=Counter();records=[]
        for r,s in zip(p["records"],q["records"],strict=True):
            g,f=restore(r)
            require(r["candidate_id"]==s["candidate_id"] and f.id==s["prior_forest_sha256"],"Operator role identity drift")
            g,f=augment(r,[v["alternative"] for v in s["new_hypotheses"]],s["refined_forest_sha256"])
            packed=pack_typed(g,f)
            c["overlay_alternatives"]+=len(s["new_hypotheses"])
            c["operator_component_occurrences"]+=len(r["operator_components"])
            c["native_nested_alternatives"]+=sum(x["route"]=="NATIVE_NESTED_SCRIPT" for x in r["new_scope_alternatives"])
            records.append({"candidate_id":r["candidate_id"],"operator_components_sha256":digest(r["operator_components"]),**summarize(packed,c)})
        total.update(c)
        rows.append({"paper":p["paper"],"page":p["page"],"counts":dict(c),"records":records})
    require(total["candidates"]==87 and len(rows)==30 and total["overlay_alternatives"]==8,"Operator cohort drift")
    write(output,ctx,{"paper":"OPERATOR","page":0,"counts":dict(total),"pages":rows,"scope_completeness":"UNKNOWN"})

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","matrix","checkpoints","rollback","slots","scope","role","output"):p.add_argument(k,type=Path)
    p.add_argument("--group",choices=GROUPS);p.add_argument("--paper")
    p.add_argument("--limit",type=int,default=4);p.add_argument("--seconds",type=int,default=22)
    p.add_argument("--operators",action="store_true");p.add_argument("--merge",type=Path)
    a=p.parse_args()
    plan=json.loads(PLAN.read_text())
    for k,v in plan["inputs"].items():require(sha(getattr(a,k))==v,"Pinned input drift "+k)
    matrix=json.loads(a.matrix.read_text());a.matrix_context=matrix["context"]
    require(matrix["base_layout_complete"] and len(matrix["pages"])==316,"Matrix roster drift")
    srcs={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    source=Path(__file__).resolve().parent.parent
    code={str(f.relative_to(source)):sha(f) for d in ("math_engine","reader") for f in (source/d).glob("*.py")}
    ctx=digest((plan,code,sha(Path(__file__)),pymupdf.VersionBind))
    a.output.mkdir(parents=True,exist_ok=True)
    if a.operators:
        operator_cohort(json.loads(a.scope.read_text()),json.loads(a.role.read_text()),a.output/"operators.json",ctx)
        print("Operator cohort complete",flush=True);return
    if a.merge:
        total=Counter();groups={};rows=[]
        for group,ids in GROUPS.items():
            c=Counter()
            for prior in matrix["pages"]:
                ident,n=prior["paper"],prior["page"]
                if ident not in ids:continue
                path=a.output/f"{ident}-{n:04d}.json"
                if not path.exists():continue
                r=read(path,ctx,(ident,n))
                require(r["pdf_sha256"]==prior["pdf_sha256"] and r["base_candidate_evidence_sha256"]==prior["layout"]["candidate_evidence_sha256"] and r["counts"]["candidates"]==prior["retained_count"],"Merged roster drift")
                c.update(r["counts"]);c["pages"]+=1
                rows.append({"paper":ident,"page":n,"counts":r["counts"],"checkpoint_sha256":digest(r)})
            groups[group]=dict(c);total.update(c)
        operators=read(a.output/"operators.json",ctx,("OPERATOR",0))["counts"] if (a.output/"operators.json").exists() else None
        result={"revision":plan["revision"],"context":ctx,"totals":dict(total),"groups":groups,"pages":rows,"operator_cohort":operators,"target_pages":316,"target_candidates":40486,"packed_complete":total["pages"]==316 and total["candidates"]==40486,"factor_search_incomplete":total["factor_INCOMPLETE"],"scope_completeness":"UNKNOWN","semantic_ast":"BLOCKED","structure_accuracy":"NOT_EVALUATED","default_changed":False}
        with a.merge.open("xb") as f:f.write(canonical(result))
        print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True));return
    require(a.group is not None or a.paper in srcs,"Group/paper required")
    start=time.monotonic();count=0
    with ZipFile(a.checkpoints) as cp,ZipFile(a.rollback) as rb,ZipFile(a.slots) as sl:
        for prior in matrix["pages"]:
            ident,n=prior["paper"],prior["page"]
            if a.paper and ident!=a.paper:continue
            if a.group and ident not in GROUPS[a.group]:continue
            path=a.output/f"{ident}-{n:04d}.json"
            if path.exists():
                read(path,ctx,(ident,n));continue
            if count>=a.limit or time.monotonic()-start>=a.seconds:return
            row=run_page((ident,n),prior,srcs[ident],ctx,a,cp,rb,sl)
            write(path,ctx,row);count+=1
            print(json.dumps({"paper":ident,"page":n,"counts":row["counts"],"seconds":round(time.monotonic()-start,2)},sort_keys=True),flush=True)
if __name__=="__main__":main()
