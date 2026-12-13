"""Pinned operator-window fusion and recursive scope pilot."""
import argparse,json
from collections import Counter
from pathlib import Path
from hashlib import sha256
import pymupdf
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from math_engine.observation_graph import build,proposals
from math_engine.evidence_fusion import FusionIndex
from math_engine.recursive_scope import scope_forest,native_lines,rid
from math_engine.source import canonical,digest,require
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.spatial_graph_matrix import PLAN as SPATIAL
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d43_fix02_local/scope_plan.json"

def fraction_audit(side,raw,bundle):
    """Diagnostic only: adjacent significant leaves near a prior rule side."""
    paths={"P:"+p.id:p for p in bundle.paths}
    neighbors={}
    for line in native_lines(raw):
        for i,k in enumerate(line):
            neighbors[k]=line[max(0,i-1):i]+line[i+1:i+2]
    out=[]
    for rec in side["records"]:
        for alt in rec["result"]["forest"]["alternatives"]:
            by={n["node_id"]:n for n in alt["nodes"]}
            def leaves(n):
                return {x for s in n["slots"] for it in s["items"] for x in (leaves(by[it["node_id"]]) if it["node_id"] else {it["source"]["local_id"]})}
            for n in alt["nodes"]:
                if n["kind"]!="FRACTION_LAYOUT":continue
                all_leaves=leaves(n)
                rule=next(k for k in all_leaves if k.startswith("P:"))
                p=paths[rule]
                x0,y0,x1,y1=p.rect
                y=(y0+y1)/2
                possibilities=[]
                for s in n["slots"]:
                    if s["name"] not in ("numerator","denominator"):continue
                    members={k for it in s["items"] for k in (leaves(by[it["node_id"]]) if it["node_id"] else {it["source"]["local_id"]})}
                    for k in sorted(members):
                        for v in neighbors.get(k,()):
                            if v in all_leaves:continue
                            g=raw[v]
                            if not g.size or g.size<=0:continue
                            h=g.size
                            a,b,c,d=g.bbox
                            cy=(b+d)/2
                            if x0-.25*h<=(a+c)/2<=x1+.25*h and ((cy<y and max(0,y-d)<=1.1*h) if s["name"]=="numerator" else (cy>y and max(0,b-y)<=1.1*h)):
                                possibilities.append((s["name"],k,v))
                out.append({"candidate_id":rec["candidate_id"],"rule":rule,"possible_adjacent_omissions":tuple(sorted(set(possibilities))),"extent":"NOT_EVALUATED"})
    return out

def run(root,side,scope,components,spatial):
    plan=json.loads(PLAN.read_text())
    paths={"side":side,"scope":scope,"components":components,"spatial":spatial}
    data={}
    for k,p in paths.items():
        require(sha256(p.read_bytes()).hexdigest()==plan["inputs"][k],"Pinned report drift: "+k)
        data[k]=json.loads(p.read_text())
    before=data["side"]
    require(before["totals"]["records"]==756 and sum(len(p["records"]) for p in before["pages"])==756 and before["totals"]["raw_leaves"]==34528 and before["totals"]["path_leaves"]==11,"Prior roster drift")
    # Preserve the prior cohort by hash; no new layout selection or mutation.
    prior={(p["paper"],p["page"]):p for p in data["spatial"]["pages"]}
    side_pages={(p["paper"],p["page"]):p for p in before["pages"]}
    op_pages={(p["paper"],p["page"]):p for p in data["scope"]["pages"]}
    component_pages={(p["paper"],p["page"]):p for p in data["components"]["pages"]}
    require(set(op_pages)==set(component_pages) and len(op_pages)==30,"Operator page roster drift")
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    rules=json.loads(SPATIAL.read_text())["rules"]
    totals=Counter()
    rows=[]
    audits=[]
    for ident,n in sorted(set(op_pages)|set(side_pages)):
        src=sources[ident]
        path=root/src[1]
        sha=src[6]
        require(path.stat().st_size==src[5] and sha256(path.read_bytes()).hexdigest()==sha,"PDF drift")
        with pymupdf.open(path) as doc:
            bundle=integrate(doc[n-1],sha)
            inp=bridge(bundle,rules)
            graph=build(inp,rules)
            old=prior[(ident,n)]
            require(inp.bundle_id==old["bundle_sha256"] and digest(graph)==old["graph_sha256"] and digest(proposals(inp,graph))==old["proposal_sha256"],"Page graph replay drift")
            raw={"R:"+g.id:g for g in bundle.raw}
            lines=native_lines(raw)
            if (ident,n) in side_pages:
                audits.extend(fraction_audit(side_pages[(ident,n)],raw,bundle))
            if (ident,n) not in op_pages:
                continue
            p=op_pages[(ident,n)]
            q=component_pages[(ident,n)]
            require(p["pdf_sha256"]==q["pdf_sha256"]==sha,"Operator source drift")
            index=FusionIndex(inp,graph)
            c=Counter()
            records=[]
            for w,comp in zip(p["records"],q["records"],strict=True):
                g=w["window"]["graph"]
                refs=tuple(tuple(r) for run in g["runs"] for r in run["glyph_refs"])+tuple(tuple(r) for r in g["space_refs"])
                require(g["candidate_id"]==comp["candidate_id"]==w["scope"]["candidate_id"] and set(refs)=={tuple(r) for r in comp["source_glyph_refs"]},"Window roster drift")
                fused=index.fuse(g["candidate_id"],g["bbox_1000"],refs)
                require(fused["source_glyph_sha256"]==g["source_glyph_sha256"] and len(refs)==g["source_glyph_count"],"Window membership drift")
                out=scope_forest(fused,raw,w["scope"],comp,lines)
                require(canonical(out)==canonical(scope_forest(fused,raw,w["scope"],comp,lines)),"Recursive scope replay drift")
                c.update(windows=1,raw_leaves=len(refs),path_leaves=fused["counts"]["path_leaves"],projected_edges=fused["counts"]["projected_edges"])
                c["baseline_structured_alternatives"]+=sum(a.alternative_id=="structured" for a in out["forest"].alternatives)
                c["native_extent_abstentions"]+=len(out["native_extent_abstentions"])
                for e in out["new_scope_alternatives"]:
                    c[e["route"]]+=1
                    if e["route"]=="NATIVE_NESTED_SCRIPT":
                        c["native_nested_edges"]+=e["nested_edges"]
                for o in out["operator_components"]:
                    c["operator_"+o["family"]]+=1
                    c["component_"+o["scope_status"]]+=1
                    c["operand_fragments"]+=len(o["operand_fragments"])
                    c["differential_components"]+=len(o["differential_components"])
                records.append(out)
            totals.update(c)
            rows.append({"paper":ident,"page":n,"pdf_sha256":sha,"counts":dict(c),"records":tuple(records)})
        require(sha256(path.read_bytes()).hexdigest()==sha,"Source changed")
    require(totals["windows"]==87 and totals["raw_leaves"]==2662 and len(audits)==11,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":sha256(PLAN.read_bytes()).hexdigest(),"prior_retained_cohort":{"records":756,"raw_leaves":34528,"path_leaves":11,"sha256":plan["inputs"]["side"],"status":"PINNED_UNCHANGED"},
            "totals":dict(totals),"pages":tuple(rows),"fraction_extent_audit":tuple(audits),"source_partition":"EXACT_PER_ALTERNATIVE",
            "structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED","full_matrix":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","side","scope","components","spatial"):p.add_argument(k,type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    out=run(a.root,a.side,a.scope,a.components,a.spatial)
    with a.output.open("xb") as f:f.write(canonical(out))
    print(json.dumps({**out,"pages":[{k:v for k,v in p.items() if k!="records"} for p in out["pages"]]},sort_keys=True))
if __name__=="__main__":main()
