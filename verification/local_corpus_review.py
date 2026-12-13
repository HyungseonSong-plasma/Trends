"""Run the frozen R1D20 proposal algorithm on already-held, exposed G1 PDFs.

No acquisition fallback. Invoke locally with the user's existing PDF directory.
"""
import argparse
import json
from collections import Counter,defaultdict
from dataclasses import replace
from pathlib import Path

from verification.generalization_check.cache import prepare_generalization
from verification.doclaynet_fresh.runner import evaluate_page,PLAN as FRESH_PLAN
from verification.doclaynet_reference.runner import digest,canonical
from verification.doclaynet_audit.runner import require

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d22_local/corpus_policy.json"


def preflight(root,manifest):
    missing=[]
    for ident,name,version,role,count,size,sha in manifest["papers"]:
        require(Path(name).name==name,"Unsafe local filename")
        p=root/name
        if not p.is_file():
            missing.append(name)
            continue
        require(p.stat().st_size==size and digest(p.read_bytes())==sha,"Local PDF identity drift: "+ident)
    require(not missing,"Missing already-held PDFs; no download fallback: "+", ".join(missing))


def run(root):
    policy=json.loads(PLAN.read_text())
    repo=PLAN.parents[2]
    cohort=policy["development"]["initial_cohort"]
    manifest=json.loads((repo/cohort["manifest"]).read_text())
    require([p[0] for p in manifest["papers"]]==cohort["papers"],"Local paper roster mismatch")
    preflight(root,manifest)
    controls=json.loads(FRESH_PLAN.read_text())["controls"]
    pages,refs,pins,_=prepare_generalization(root)
    require(len(pages)==cohort["pages"] and sum(map(len,refs.values()))==cohort["draft_regions"],"Local cohort scope drift")
    totals=defaultdict(Counter)
    per_paper=defaultdict(lambda:defaultdict(Counter))
    records=[]
    seen=set()
    for p in pages:
        key=(p.paper,p.page)
        require(key not in seen and key in refs,"Page identity drift")
        seen.add(key)
        rs=[{"region_id":r["object_id"],"bbox_1000":r["bbox"]} for r in refs[key]]
        opaque=digest(canonical([p.paper,p.page]))
        result=evaluate_page(replace(p,paper=opaque),rs,controls)
        for stage,t in result["stages"].items():
            counts={k:t[k] for k in ("candidates","covered","matched")}
            counts.update(pages=1,annotations=len(rs))
            totals[stage].update(counts)
            per_paper[p.paper][stage].update(counts)
        records.append({"paper":p.paper,"page":p.page,"annotations":len(rs),**result})
    require(seen==set(refs),"Missing local reference pages")
    return {"revision":policy["revision"],"policy_sha256":digest(PLAN.read_bytes()),
            "scope":"EXPOSED_DEVELOPMENT_ONLY","controls":controls,"totals":totals,"by_paper":per_paper,
            "source_pins":pins,"pages":records,"raw_pdf_export":False,"external_acquisition":False,
            "reference_review":"NOT_EVALUATED","adoption":"BLOCKED","generalization":"NOT_EVALUATED",
            "final_holdout":"NOT_EVALUATED","default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("existing_pdf_root",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    r=run(a.existing_pdf_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ("pages","source_pins")},sort_keys=True))


if __name__=="__main__":
    main()
