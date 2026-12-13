"""Hash-pinned replay of all candidates on nine rollback pages."""
import argparse,json
from pathlib import Path
from collections import Counter
from hashlib import sha256
from zipfile import ZipFile
import pymupdf
from math_engine.source import canonical,digest,require
from math_engine.evidence_fusion import FusionIndex
from math_engine.side_order_evidence import improve,native_pairs
from math_engine.rollback_alternatives import retain_attempt
from math_engine.observation_graph import build,proposals
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.spatial_graph_matrix import PLAN as SPATIAL
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d46_fix01_local/rollback_plan.json"

def inputs(args):
    plan=json.loads(PLAN.read_text())
    for k in ("matrix","checkpoints","spatial"):
        require(sha256(getattr(args,k).read_bytes()).hexdigest()==plan["inputs"][k],"Pinned input drift "+k)
    matrix=json.loads(args.matrix.read_text())
    require(matrix["context"]==plan["context"] and matrix["base_layout_complete"] and len(matrix["pages"])==316,"Matrix drift")
    pages={(p["paper"],p["page"]):p for p in matrix["pages"] if p["layout"]["counts"].get("rollbacks",0)}
    require(len(pages)==9 and sum(p["layout"]["counts"]["rollbacks"] for p in pages.values())==371,"Rollback roster drift")
    spatial={(p["paper"],p["page"]):p for p in json.loads(args.spatial.read_text())["pages"]}
    srcs={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    ctx=digest((sha256(PLAN.read_bytes()).hexdigest(),sha256(Path(__file__).read_bytes()).hexdigest(),sha256((Path(__file__).resolve().parent.parent/"math_engine/rollback_alternatives.py").read_bytes()).hexdigest(),pymupdf.VersionBind))
    return plan,pages,spatial,srcs,ctx

def load(z,stage,key,plan):
    p,n=key
    data=z.read(f"{stage}/{p}-{n:04d}.json")
    x=json.loads(data);r=x["row"]
    require(canonical(x)==data and x["context"]==plan["context"] and x["row_sha256"]==digest(r) and (r["paper"],r["page"])==key,"Checkpoint drift")
    return r

def replay(args,key,plan,prior,spatial,src,ctx):
    ident,n=key
    with ZipFile(args.checkpoints) as z:
        t=load(z,"triage",key,plan);l=load(z,"layout",key,plan)
    require(digest(t)==l["triage_sha256"] and digest(l["candidates"])==l["candidate_evidence_sha256"],"Checkpoint roster drift")
    require({k:v for k,v in t.items() if k!="retained"}=={k:v for k,v in prior.items() if k!="layout"} and {k:v for k,v in l.items() if k!="candidates"}=={**prior["layout"],"paper":ident,"page":n,"pdf_sha256":prior["pdf_sha256"]},"Merged checkpoint drift")
    path=args.root/src[1];sha=src[6]
    require(path.stat().st_size==src[5] and sha256(path.read_bytes()).hexdigest()==sha==prior["pdf_sha256"],"PDF drift")
    c=Counter();rows=[]
    with pymupdf.open(path) as doc:
        bundle=integrate(doc[n-1],sha)
        inp=bridge(bundle,json.loads(SPATIAL.read_text())["rules"])
        graph=build(inp,json.loads(SPATIAL.read_text())["rules"])
        require(inp.bundle_id==l["bundle_sha256"]==spatial["bundle_sha256"] and digest(graph)==l["graph_sha256"]==spatial["graph_sha256"] and digest(proposals(inp,graph))==spatial["proposal_sha256"],"Graph drift")
        index=FusionIndex(inp,graph)
        raw={"R:"+g.id:g for g in bundle.raw};pairs=native_pairs(raw)
        for q,old in zip(t["retained"],l["candidates"],strict=True):
            fused=index.fuse(q["candidate_id"],q["bbox_1000"],q["glyph_refs"])
            out=improve(fused,raw,pairs)
            require(q["candidate_id"]==old["candidate_id"] and digest(fused)==old["fused_sha256"] and digest(out)==old["layout_sha256"] and out["result"]["counts"]==old["counts"],"Prior candidate replay drift")
            c["candidates_replayed"]+=1
            if not out["rollback"]:continue
            v=retain_attempt(fused,out)
            require(canonical(v)==canonical(retain_attempt(fused,out)),"Refinement replay drift")
            c["rollbacks"]+=1;c[v["status"]]+=1
            c["new_alternatives"]+=len(v["novel_alternative_ids"])
            c["source_leaves"]+=v["prior_counts"]["source_leaves"]
            c["prior_structured_leaves"]+=v["prior_counts"]["structured_leaves"]
            c["attempt_structured_leaves"]+=v["attempt_counts"]["structured_leaves"]
            c["prior_nodes"]+=v["prior_counts"]["layout_nodes"]
            c["attempt_nodes"]+=v["attempt_counts"]["layout_nodes"]
            c["added_relations"]+=len(v["added_relation_evidence"])
            c["equal_membership_topology_changes"]+=len(v["equal_membership_topology_changes"])
            c.update("lost_"+x["kind"] for x in v["changes"])
            c.update("lost_"+x["node"][0] for x in v["changes"])
            c.update("attempt_diag_"+x["kind"] for x in v["attempt_unresolved"])
            rows.append(v)
    require(sha256(path.read_bytes()).hexdigest()==sha,"PDF changed")
    require(c["rollbacks"]==l["counts"]["rollbacks"] and c["candidates_replayed"]==t["retained_count"],"Page roster drift")
    return {"context":ctx,"paper":ident,"page":n,"pdf_sha256":sha,"counts":dict(c),"records":tuple(rows)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","matrix","checkpoints","spatial","output"):p.add_argument(k,type=Path)
    p.add_argument("--page",nargs=2);p.add_argument("--merge",action="store_true")
    a=p.parse_args()
    plan,pages,spatial,srcs,ctx=inputs(a)
    a.output.mkdir(parents=True,exist_ok=True)
    if a.merge:
        total=Counter();rows=[];distinct=set();distinct_new=set()
        for key in sorted(pages):
            path=a.output/f"{key[0]}-{key[1]:04d}.json"
            x=json.loads(path.read_text());r=x["row"]
            require(canonical(x)==path.read_bytes() and x["sha256"]==digest(r) and r["context"]==ctx and (r["paper"],r["page"])==key,"Refinement checkpoint drift")
            require(r["counts"]["rollbacks"]==pages[key]["layout"]["counts"]["rollbacks"] and r["counts"]["candidates_replayed"]==pages[key]["retained_count"],"Merged count drift")
            total.update(r["counts"])
            for v in r["records"]:
                for ch in v["changes"]:distinct.add((key,digest((ch["node"],ch["before_tree"],ch["after_tree"]))))
                for alt in v["forest"]["alternatives"]:
                    if alt["alternative_id"] in v["novel_alternative_ids"]:
                        from math_engine.forest_composition import restore
                        from math_engine.rollback_alternatives import topology
                        _,f=restore({"graph":v["graph"],"forest":v["forest"]})
                        obj=next(a for a in f.alternatives if a.alternative_id==alt["alternative_id"])
                        distinct_new.add((key,topology(obj)))
            rows.append({"paper":key[0],"page":key[1],"counts":r["counts"],"row_sha256":x["sha256"]})
        require(total["rollbacks"]==371,"Rollback denominator drift")
        result={"revision":plan["revision"],"context":ctx,"totals":dict(total),"pages":rows,"distinct_changed_node_pairs":len(distinct),"distinct_new_alternative_topologies":len(distinct_new),"other_pages_pinned":307,"source_partition":"EXACT_PER_ALTERNATIVE","selection":"NONE","semantic_ast":"BLOCKED","structure_accuracy":"NOT_EVALUATED","default_changed":False}
        with (a.output/"summary.json").open("xb") as f:f.write(canonical(result))
        print(json.dumps(result,sort_keys=True))
    else:
        key=(a.page[0],int(a.page[1]))
        require(key in pages,"Unknown rollback page")
        row=replay(a,key,plan,pages[key],spatial[key],srcs[key[0]],ctx)
        path=a.output/f"{key[0]}-{key[1]:04d}.json"
        with path.open("xb") as f:f.write(canonical({"sha256":digest(row),"row":row}))
        print(json.dumps({"page":key,"counts":row["counts"]},sort_keys=True))
if __name__=="__main__":main()
