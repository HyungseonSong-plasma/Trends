"""Replay all frozen R1D44 records, report factored choice counts and substitutions."""
import argparse,json
from pathlib import Path
from hashlib import sha256
from collections import Counter
from math_engine.source import canonical,digest,require
from math_engine.packed_forest import pack
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d44_fix01_local/packed_plan.json"
def run(side,scope,composition):
    plan=json.loads(PLAN.read_text())
    data={}
    for k,p in (("side",side),("scope",scope),("composition",composition)):
        require(sha256(p.read_bytes()).hexdigest()==plan["inputs"][k],"Pinned input drift")
        data[k]=json.loads(p.read_text())
    total=Counter()
    cohorts={}
    unique=set()
    for cohort in ("side","scope"):
        c=Counter()
        pages=[]
        for p,q in zip(data[cohort]["pages"],data["composition"]["cohorts"][cohort]["pages"],strict=True):
            require((p["paper"],p["page"],p["pdf_sha256"])==(q["paper"],q["page"],q["pdf_sha256"]),"Page identity drift")
            rows=[]
            for original,prior in zip(p["records"],q["records"],strict=True):
                rec=original["result"] if cohort=="side" else original
                out=pack(rec,prior)
                require(canonical(out)==canonical(pack(rec,prior)),"Packed forest replay drift")
                c.update(records=1,source_leaves=out["source_leaves"],original_alternatives=len(out["original_alternative_ids"]),
                         prior_materialized_combinations=len(prior["maximal_combinations"]),prior_novel_alternatives=len(prior["new_alternatives"]),
                         new_hypotheses=len(out["new_hypotheses"]))
                for name in ("base","expanded"):
                    f=out[name+"_factors"]
                    c[name+"_components"]+=len(f["components"])
                    c[name+"_local_choices"]+=f["local_choice_count"]
                    c[name+"_states"]+=f["search_states"]
                    c[name+"_"+f["status"]]+=1
                    if f["combination_count"] is not None:
                        c[name+"_combination_count_known_sum"]+=f["combination_count"]
                        c[name+"_max_combinations"]=max(c[name+"_max_combinations"],f["combination_count"])
                c["prior_limited_recovered"]+=prior["search_status"]!="COMPLETE" and out["base_factors"]["status"]=="COMPLETE"
                c["records_with_substitution"]+=bool(out["new_hypotheses"])
                c.update("substitution_"+a["status"] for a in out["substitution_audit"])
                c["substitution_limit_records"]+=out["substitution_status"]=="INCOMPLETE"
                for h in out["new_hypotheses"]:
                    unique.add((p["paper"],p["page"],h["id"]))
                rows.append(out)
            pages.append({"paper":p["paper"],"page":p["page"],"pdf_sha256":p["pdf_sha256"],"records":tuple(rows)})
        for k,v in c.items():
            if k.endswith("_max_combinations"):
                total[k]=max(total[k],v)
            else:
                total[k]+=v
        cohorts[cohort]={"totals":dict(c),"pages":tuple(pages)}
    require(total["records"]==843 and total["source_leaves"]==37263 and total["original_alternatives"]==1267 and total["prior_novel_alternatives"]==472,"Denominator drift")
    return {"revision":plan["revision"],"plan_sha256":sha256(PLAN.read_bytes()).hexdigest(),"totals":dict(total),"cohorts":cohorts,
            "distinct_substitution_topologies":len(unique),"prior_replay":"EXACT","source_partition":"EXACT_PER_MATERIALIZED_ALTERNATIVE",
            "selection":"NONE","scope_completeness":"UNKNOWN","structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED",
            "adoption":"BLOCKED","full_matrix":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","external_acquisition":False,
            "raw_pdf_export":False,"source_text_export":False,"default_changed":False}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("side","scope","composition"):p.add_argument(k,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=run(a.side,a.scope,a.composition)
    with a.output.open("xb") as f:f.write(canonical(result))
    print(json.dumps({**result,"cohorts":{k:v["totals"] for k,v in result["cohorts"].items()}},sort_keys=True))
if __name__=="__main__":main()
