"""Replay frozen fusion evidence and validate recursive layout forest."""
import argparse,json
from pathlib import Path
from hashlib import sha256
from collections import Counter
from math_engine.recursive_layout import parse
from math_engine.source import canonical,digest,require
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d43_local/layout_plan.json"

def run(prior):
    plan=json.loads(PLAN.read_text())
    require(sha256(prior.read_bytes()).hexdigest()==plan["prior_sha256"],"Prior fusion drift")
    old=json.loads(prior.read_text())
    total=Counter()
    pages=[]
    for page in old["pages"]:
        c=Counter()
        rows=[]
        for rec in page["records"]:
            out=parse(rec)
            require(canonical(out)==canonical(parse(rec)),"Recursive layout replay drift")
            require(out["counts"]["raw_leaves"]==rec["counts"]["raw_leaves"] and out["counts"]["path_leaves"]==rec["counts"]["path_leaves"],"Source roster drift")
            require(out["counts"]["structured_leaves"]+out["counts"]["residual_leaves"]==len(rec["layout_universe"]),"Partition drift")
            c.update(out["counts"])
            c["records"]+=1
            c["with_layout"]+=bool(out["counts"]["layout_nodes"])
            c["with_nesting"]+=bool(out["counts"]["nested_edges"])
            c.update("diagnostic_"+r["kind"] for r in out["unresolved"])
            rows.append(out)
        total.update(c)
        pages.append({"paper":page["paper"],"page":page["page"],"pdf_sha256":page["pdf_sha256"],"counts":dict(c),"records":tuple(rows)})
    require(total["records"]==756 and total["raw_leaves"]==34528 and total["path_leaves"]==11,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":sha256(PLAN.read_bytes()).hexdigest(),"prior_sha256":plan["prior_sha256"],
        "totals":dict(total),"pages":tuple(pages),"source_partition":"EXACT","prior_replay":"HASH_PINNED_FUSION",
        "structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED","full_matrix":"NOT_EVALUATED",
        "final_holdout":"NOT_EVALUATED","external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("prior",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    out=run(a.prior)
    with a.output.open("xb") as f:f.write(canonical(out))
    print(json.dumps({**out,"pages":[{k:v for k,v in p.items() if k!="records"} for p in out["pages"]]},sort_keys=True))
if __name__=="__main__":main()
