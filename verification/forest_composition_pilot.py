"""Replay both frozen candidate cohorts and serialize new alternatives only."""
import argparse,json
from pathlib import Path
from hashlib import sha256
from collections import Counter
from math_engine.source import canonical,digest,require
from math_engine.forest_composition import compose
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d44_local/forest_plan.json"

def run(side,scope):
    plan=json.loads(PLAN.read_text())
    totals=Counter()
    cohorts={}
    distinct=set()
    for cohort,path in (("side",side),("scope",scope)):
        require(sha256(path.read_bytes()).hexdigest()==plan["inputs"][cohort],"Prior report drift")
        data=json.loads(path.read_text())
        counts=Counter()
        pages=[]
        for page in data["pages"]:
            rows=[]
            for original in page["records"]:
                rec=original["result"] if cohort=="side" else original
                out=compose(rec)
                require(canonical(out)==canonical(compose(rec)),"Composition replay drift")
                require(out["prior_forest_sha256"]==digest(rec["forest"]) and out["prior_graph_sha256"]==digest(rec["graph"]),"Prior graph/forest drift")
                require(out["source_leaves"]==len(rec["forest"]["universe"]),"Source roster drift")
                counts.update(records=1,source_leaves=out["source_leaves"],original_alternatives=len(out["original_alternative_ids"]),
                              root_hypotheses=len(out["root_hypotheses"]),new_alternatives=len(out["new_alternatives"]),search_states=out["search_states"],
                              maximal_combinations=len(out["maximal_combinations"]))
                counts.update("pair_"+v for _,_,v in out["pair_audit"])
                counts["records_with_new"]+=bool(out["new_alternatives"])
                counts["records_with_conflicts"]+=any(v not in ("DISJOINT","EXACT_SUBTREE") for _,_,v in out["pair_audit"])
                counts["records_with_multiple_maximal"]+=len(out["maximal_combinations"])>1
                counts["search_"+out["search_status"]]+=1
                counts["raw_leaves"]+=sum(r["kind"]=="glyph" for r in rec["forest"]["universe"])
                counts["path_leaves"]+=sum(r["kind"]=="paint" for r in rec["forest"]["universe"])
                for h in out["root_hypotheses"]:
                    distinct.add((page["paper"],page["page"],h["id"]))
                for a in out["new_alternatives"]:
                    counts["new_structured_leaves"]+=a["structured_leaves"]
                    counts["new_residual_leaves"]+=a["residual_leaves"]
                rows.append(out)
            pages.append({"paper":page["paper"],"page":page["page"],"pdf_sha256":page["pdf_sha256"],"records":tuple(rows)})
        totals.update(counts)
        cohorts[cohort]={"totals":dict(counts),"pages":tuple(pages)}
    require(totals["records"]==843 and totals["raw_leaves"]==37190 and totals["path_leaves"]==73,"Cohort denominator drift")
    require(cohorts["side"]["totals"]["records"]==756 and cohorts["scope"]["totals"]["records"]==87,"Cohort identity drift")
    return {"revision":plan["revision"],"plan_sha256":sha256(PLAN.read_bytes()).hexdigest(),"totals":dict(totals),
            "distinct_page_root_topologies":len(distinct),"cohorts":cohorts,"source_partition":"EXACT_PER_ALTERNATIVE",
            "prior_forest_replay":"EXACT","selection":"NONE","structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED",
            "scope_completeness":"UNKNOWN","adoption":"BLOCKED","full_matrix":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("side",type=Path)
    p.add_argument("scope",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    result=run(a.side,a.scope)
    with a.output.open("xb") as f:f.write(canonical(result))
    print(json.dumps({**result,"cohorts":{k:v["totals"] for k,v in result["cohorts"].items()}},sort_keys=True))
if __name__=="__main__":main()
