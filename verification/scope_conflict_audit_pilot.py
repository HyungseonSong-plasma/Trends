"""Audit all pinned packed records, source-ground only conflict pages."""
import argparse,json
from collections import Counter
from hashlib import sha256
from pathlib import Path
import pymupdf
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from math_engine.scope_conflict_audit import audit
from math_engine.recursive_scope import native_lines
from math_engine.source import canonical,digest,require
from math_engine.forest_composition import restore
from math_engine.semantic_admission import admission_reasons
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.spatial_graph_matrix import PLAN as SPATIAL
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d44_fix02_local/audit_plan.json"

def run(root,composition,packed,scope,spatial):
    plan=json.loads(PLAN.read_text())
    data={}
    for k,p in (("composition",composition),("packed",packed),("scope",scope),("spatial",spatial)):
        require(sha256(p.read_bytes()).hexdigest()==plan["inputs"][k],"Pinned input drift: "+k)
        data[k]=json.loads(p.read_text())
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    rules=json.loads(SPATIAL.read_text())["rules"]
    source_rows={(p["paper"],p["page"]):p for p in data["spatial"]["pages"]}
    scope_rows={(p["paper"],p["page"]):p for p in data["scope"]["pages"]}
    totals=Counter()
    distinct={}
    pages=[]
    for cohort in ("side","scope"):
        for p,q in zip(data["composition"]["cohorts"][cohort]["pages"],data["packed"]["cohorts"][cohort]["pages"],strict=True):
            ident,n=p["paper"],p["page"]
            require((ident,n,p["pdf_sha256"])==(q["paper"],q["page"],q["pdf_sha256"]),"Page drift")
            need=any(k=="CONTAINMENT_WITHOUT_SUBTREE" for rec in p["records"] for a,b,k in rec["pair_audit"])
            raw={}
            agree=set()
            lines=()
            bundle_id=None
            if need:
                src=sources[ident]
                path=root/src[1]
                sha=src[6]
                require(path.stat().st_size==src[5] and sha256(path.read_bytes()).hexdigest()==sha==p["pdf_sha256"],"PDF drift")
                with pymupdf.open(path) as doc:
                    bundle=integrate(doc[n-1],sha)
                    inp=bridge(bundle,rules)
                    bundle_id=inp.bundle_id
                    require(bundle_id==source_rows[(ident,n)]["bundle_sha256"],"Bundle replay drift")
                    raw={"R:"+g.id:g for g in bundle.raw}
                    lines=native_lines(raw)
                    active={o.id for o in inp.observations if o.active}
                    agree={rs[0] for t,rs,s,a in inp.raw_links if t in active and s=="MUTUAL_UNIQUE" and a=="AGREE"}
                require(sha256(path.read_bytes()).hexdigest()==sha,"PDF changed")
                totals["source_pages_replayed"]+=1
            actual={r["candidate_id"]:r for r in scope_rows[(ident,n)]["records"]} if cohort=="scope" else {}
            records=[]
            for rec,prior in zip(p["records"],q["records"],strict=True):
                require(rec["candidate_id"]==prior["candidate_id"] and digest(rec)==prior["prior_composition_sha256"] and rec["prior_forest_sha256"]==prior["prior_forest_sha256"],"Prior identity drift")
                require(prior["selected_alternative_id"] is None and prior["scope_completeness"]=="UNKNOWN","Unexpected selection or scope")
                expected={(a["outer"],a["child"]) for a in prior["substitution_audit"]}
                out=audit(rec,raw,agree,lines) if expected else ()
                require({(a["outer"],a["child"]) for a in out}==expected and len(out)==len(expected),"Conflict roster drift")
                if out:
                    require(cohort=="scope" and bundle_id is not None,"Unexpected cohort")
                    original=actual[rec["candidate_id"]]
                    g,f=restore(original)
                    require(g.id==rec["prior_graph_sha256"] and f.id==rec["prior_forest_sha256"] and all(x.snapshot_id==bundle_id for x in f.universe),"Source namespace drift")
                    reasons=admission_reasons(f,None)
                    require(canonical(out)==canonical(audit(rec,raw,agree,lines)),"Audit replay drift")
                else:
                    # The hash-pinned prior explicitly records no selection;
                    # no assessment exists in either prior cohort.
                    reasons=("NO_EXPLICIT_SELECTION","NO_SCOPE_ASSESSMENT","NO_INDEPENDENT_STRUCTURAL_REVIEW","NO_AMBIGUITY_RESOLUTION","NO_OPERATOR_SCOPE_ASSESSMENT")
                require(bool(reasons),"Unexpected admission")
                for row in out:
                    k=(ident,n,row["outer"],row["child"])
                    require(k not in distinct or distinct[k]==row["status"],"Distinct pair classification drift")
                    distinct[k]=row["status"]
                    totals[row["status"]]+=1
                totals.update(records=1,conflicts=len(out),records_with_conflicts=bool(out),blocked=1,source_leaves=prior["source_leaves"],original_alternatives=len(prior["original_alternative_ids"]))
                records.append({"candidate_id":rec["candidate_id"],"prior_packed_sha256":digest(prior),"audit":out,
                                "admission":"BLOCKED","admission_reasons":reasons,"selected_alternative_id":None})
            pages.append({"cohort":cohort,"paper":ident,"page":n,"records":tuple(records)})
    require(totals["records"]==843 and totals["conflicts"]==63 and totals["records_with_conflicts"]==9 and totals["source_pages_replayed"]==3 and totals["source_leaves"]==37263 and totals["original_alternatives"]==1267,"Denominator drift")
    return {"revision":plan["revision"],"plan_sha256":sha256(PLAN.read_bytes()).hexdigest(),"totals":dict(totals),"distinct_conflicts":dict(Counter(distinct.values())),
            "pages":tuple(pages),"prior_forest":"UNCHANGED_BY_PINNED_REFERENCE","scope_completeness":"UNKNOWN","structure_accuracy":"NOT_EVALUATED",
            "semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED","full_matrix":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","composition","packed","scope","spatial"):p.add_argument(k,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    out=run(a.root,a.composition,a.packed,a.scope,a.spatial)
    with a.output.open("xb") as f:f.write(canonical(out))
    print(json.dumps({k:v for k,v in out.items() if k!="pages"},sort_keys=True))
if __name__=="__main__":main()
