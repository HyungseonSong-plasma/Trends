"""Compose immutable existing layout evidence; no additional PDF extraction."""
import argparse
import json
from pathlib import Path
from collections import Counter
from verification.layout_composition import from_graph
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d36_local/composition_plan.json"

def identity(p):
    return (p["paper"],p["page"],p["pdf_sha256"])

def counts(rows):
    c=Counter()
    for r in rows:
        c.update(records=1,glyph_occurrences=r["source_glyph_count"],regions=len(r["regions"]),
                 evidence_only=len(r["evidence_only"]),conflicts=len(r["conflicts"]),
                 unresolved_regions=len(r["unresolved_region_ids"]),nested_edges=len(r["parent_edges"]),
                 forest_roots=len(r["forest"]),residual_glyph_occurrences=len(r["residual_glyph_refs"]))
        c["records_with_forest"]+=bool(r["forest"])
        c["records_with_nesting"]+=bool(r["parent_edges"])
        c.update("region_"+a["kind"] for a in r["regions"])
        c.update("conflict_"+a["kind"] for a in r["conflicts"])
    c["composed_glyph_occurrences"]=c["glyph_occurrences"]-c["residual_glyph_occurrences"]
    return c

def run(structure,grouping,scope,components):
    plan=json.loads(PLAN.read_text())
    data={}
    for k,p in (("structure",structure),("grouping",grouping),("scope",scope),("components",components)):
        require(digest(p.read_bytes())==plan["inputs"][k],"Pinned input drift")
        data[k]=json.loads(p.read_text())
    cohorts={}
    for name,left,right in (("RETAINED_CANDIDATES",data["structure"],data["grouping"]),("OPERATOR_SOURCE_WINDOWS",data["scope"],data["components"])):
        pages=[]
        totals=Counter()
        seen=set()
        for a,b in zip(left["pages"],right["pages"],strict=True):
            require(identity(a)==identity(b),"Page identity drift")
            rows=[]
            for x,y in zip(a.get("graphs",a.get("records")),b["records"],strict=True):
                if name=="RETAINED_CANDIDATES":
                    graph=x
                    args=(graph,y)
                else:
                    graph=x["window"]["graph"]
                    require(tuple(y["anchor_ref"])==tuple(x["window"]["anchor_ref"]),"Window anchor drift")
                    args=(graph,None,x["scope"],y)
                require(graph["candidate_id"] not in seen,"Duplicate candidate")
                seen.add(graph["candidate_id"])
                row=from_graph(*args)
                require(canonical(row)==canonical(from_graph(*args)),"Composition replay drift")
                rows.append(row)
            c=counts(rows)
            totals.update(c)
            pages.append({"paper":a["paper"],"page":a["page"],"pdf_sha256":a["pdf_sha256"],"counts":dict(c),"records":rows})
        cohorts[name]={"counts":dict(totals),"pages":pages}
    a=cohorts["RETAINED_CANDIDATES"]["counts"]
    b=cohorts["OPERATOR_SOURCE_WINDOWS"]["counts"]
    require(a["records"]==756 and a["glyph_occurrences"]==34528 and b["records"]==87 and b["glyph_occurrences"]==2662,"Cohort denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"input_replay":"HASH_PINNED_LINKED_EVIDENCE",
            "cohorts":cohorts,"source_partition":"EXACT","pdf_reextraction":"NOT_EVALUATED",
            "structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED",
            "generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","external_acquisition":False,
            "raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("structure","grouping","scope","components"):
        p.add_argument(n,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=run(a.structure,a.grouping,a.scope,a.components)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({**result,"cohorts":{k:v["counts"] for k,v in result["cohorts"].items()}},sort_keys=True))

if __name__=="__main__":
    main()
