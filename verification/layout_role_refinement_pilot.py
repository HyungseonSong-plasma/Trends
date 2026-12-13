"""Replay frozen layouts, source-ground role refinements on conflict pages."""
import argparse,json
from pathlib import Path
from hashlib import sha256
from collections import Counter
import pymupdf
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from math_engine.recursive_scope import native_lines
from math_engine.layout_role_refinement import refine
from math_engine.source import canonical,digest,require
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.spatial_graph_matrix import PLAN as SPATIAL
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d44_fix03_local/role_plan.json"

def run(root,paths):
    plan=json.loads(PLAN.read_text())
    data={}
    for k,p in paths.items():
        require(sha256(p.read_bytes()).hexdigest()==plan["inputs"][k],"Pinned report drift: "+k)
        data[k]=json.loads(p.read_text())
    srcs={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    rules=json.loads(SPATIAL.read_text())["rules"]
    spatial={(p["paper"],p["page"]):p for p in data["spatial"]["pages"]}
    audit_pages={(p["cohort"],p["paper"],p["page"]):p for p in data["audit"]["pages"]}
    total=Counter()
    pages=[]
    distinct=set()
    relation_pairs=set()
    for cohort in ("side","scope"):
        for orig,p,q in zip(data[cohort]["pages"],data["composition"]["cohorts"][cohort]["pages"],data["packed"]["cohorts"][cohort]["pages"],strict=True):
            ident,n=p["paper"],p["page"]
            require((ident,n,p["pdf_sha256"])==(orig["paper"],orig["page"],orig["pdf_sha256"])==(q["paper"],q["page"],q["pdf_sha256"]),"Page roster drift")
            a=audit_pages[(cohort,ident,n)]
            raw={}
            agree=set()
            lines=()
            bundle_id=None
            if any(x["audit"] for x in a["records"]):
                src=srcs[ident]
                path=root/src[1]
                sha=src[6]
                require(path.stat().st_size==src[5] and sha256(path.read_bytes()).hexdigest()==sha==p["pdf_sha256"],"PDF drift")
                with pymupdf.open(path) as doc:
                    bundle=integrate(doc[n-1],sha)
                    inp=bridge(bundle,rules)
                    bundle_id=inp.bundle_id
                    require(bundle_id==spatial[(ident,n)]["bundle_sha256"],"Bundle drift")
                    raw={"R:"+g.id:g for g in bundle.raw}
                    lines=native_lines(raw)
                    active={o.id for o in inp.observations if o.active}
                    agree={rs[0] for t,rs,s,v in inp.raw_links if t in active and s=="MUTUAL_UNIQUE" and v=="AGREE"}
                require(sha256(path.read_bytes()).hexdigest()==sha,"PDF changed")
                total["source_pages_replayed"]+=1
            rows=[]
            for orig_rec,comp,pack,audit_rec in zip(orig["records"],p["records"],q["records"],a["records"],strict=True):
                rec=orig_rec["result"] if cohort=="side" else orig_rec
                if audit_rec["audit"]:
                    require(all(x["snapshot_id"]==bundle_id for x in rec["forest"]["universe"]),"Source namespace drift")
                out=refine(rec,comp,pack,audit_rec,raw,agree,lines)
                require(canonical(out)==canonical(refine(rec,comp,pack,audit_rec,raw,agree,lines)),"Refinement replay drift")
                total.update(records=1,source_leaves=out["source_leaves"],original_alternatives=out["original_alternatives"],relations=len(out["relations"]),new_hypotheses=len(out["new_hypotheses"]))
                total["records_with_new"]+=bool(out["new_hypotheses"])
                total["expanded_"+out["expanded_factors"]["status"]]+=1
                if out["expanded_factors"]["combination_count"] is not None:
                    total["expanded_combination_sum"]+=out["expanded_factors"]["combination_count"]
                for rel in out["relations"]:
                    total[rel.kind]+=1
                    relation_pairs.add((ident,n,rel.outer,rel.child,rel.kind))
                for h in out["new_hypotheses"]:
                    distinct.add((ident,n,h["id"]))
                    total["overlay_leaf_occurrences"]+=len(h["overlay_ids"])
                rows.append(out)
            pages.append({"cohort":cohort,"paper":ident,"page":n,"records":tuple(rows)})
    require(total["records"]==843 and total["source_leaves"]==37263 and total["original_alternatives"]==1267 and total["relations"]==63 and total["source_pages_replayed"]==3,"Denominator drift")
    return {"revision":plan["revision"],"plan_sha256":sha256(PLAN.read_bytes()).hexdigest(),"totals":dict(total),"distinct_role_topologies":len(distinct),
        "distinct_relation_pairs":dict(Counter(x[-1] for x in relation_pairs)),"pages":tuple(pages),"prior_forest":"EXACT_RESTORED_AND_PRESERVED",
        "source_partition":"EXACT_PER_ALTERNATIVE","selection":"NONE","scope_completeness":"UNKNOWN","structure_accuracy":"NOT_EVALUATED",
        "semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED","full_matrix":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","external_acquisition":False,
        "raw_pdf_export":False,"source_text_export":False,"default_changed":False}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    for k in ("audit","packed","composition","scope","side","spatial"):p.add_argument(k,type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    result=run(a.root,{k:getattr(a,k) for k in ("audit","packed","composition","scope","side","spatial")})
    with a.output.open("xb") as f:f.write(canonical(result))
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))
if __name__=="__main__":main()
