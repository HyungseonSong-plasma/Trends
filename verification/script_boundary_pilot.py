"""Audit all prior conflicts and replay repaired composition on immutable records."""
import argparse
import json
from collections import Counter
from pathlib import Path
from reader.pdf_reader import PDFReader
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.operator_layout_pilot import glyph_map
from verification.script_boundary_repair import repair
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d38_local/boundary_plan.json"

def run(root,prior):
    plan=json.loads(PLAN.read_text())
    require(digest(prior.read_bytes())==plan["prior_sha256"],"Pinned report drift")
    old=json.loads(prior.read_text())
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    total=Counter()
    cohorts={}
    cache={}
    for name,cohort in old["cohorts"].items():
        pages=[]
        counts=Counter()
        for page in cohort["pages"]:
            ident,n=page["paper"],page["page"]
            key=(ident,n)
            gm={}
            if page["counts"]["conflicts"]:
                if key not in cache:
                    r=sources[ident]
                    path=root/r[1]
                    require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6]==page["pdf_sha256"],"Source identity drift")
                    raw,detail=next((p,d) for p,d in PDFReader().pages_with_detail(path) if p.number==n)
                    cache[key]=glyph_map(raw,detail)[0]
                    require(digest(path.read_bytes())==r[6],"Source changed")
                gm=cache[key]
            rows=[]
            c=Counter()
            for rec in page["records"]:
                out=repair(rec,gm,plan["geometry"])
                require(canonical(out)==canonical(repair(rec,gm,plan["geometry"])),"Repair replay drift")
                rows.append(out)
                before={r["id"]:r for r in rec["regions"]}
                retained=[r for r in out["regions"] if r["id"] not in out["unresolved_region_ids"]]
                c.update(records=1,glyph_occurrences=out["source_glyph_count"],prior_conflicts=len(rec["conflicts"]),
                         conflicts=len(out["conflicts"]),audited_conflicts=len(out["audit"]),prior_retained=out["original_retained_count"],
                         new_prior_retained=len(out["newly_retained_prior_ids"]),retained_rebuilt=len(out["retained_rebuilt_ids"]),
                         rollbacks=int(out["rollback"]),nested_edges=len(out["parent_edges"]),
                         retained_regions=len(retained),residual_glyph_occurrences=len(out["residual_glyph_refs"]),
                         repair_fragments=len(out["repairs"]),affected_records=int(bool(out["repairs"])))
                c.update("fragment_"+x["status"] for x in out["repairs"])
                c.update("new_prior_"+before[i]["kind"] for i in out["newly_retained_prior_ids"])
                c.update("retained_"+r["kind"] for r in retained)
                for a in out["audit"]:
                    c["conflict_with_disconnected"]+=any(d and d["disconnected"] for d in (a["left_diagnosis"],a["right_diagnosis"]))
                    c["conflict_with_radical_base"]+=any(d and d["radical_base"] for d in (a["left_diagnosis"],a["right_diagnosis"]))
            counts.update(c)
            pages.append({"paper":ident,"page":n,"pdf_sha256":page["pdf_sha256"],"counts":dict(c),"records":rows})
        counts["composed_glyph_occurrences"]=counts["glyph_occurrences"]-counts["residual_glyph_occurrences"]
        require(counts["records"]==cohort["counts"]["records"] and counts["glyph_occurrences"]==cohort["counts"]["glyph_occurrences"],"Cohort denominator drift")
        cohorts[name]={"counts":dict(counts),"pages":pages}
        total.update(counts)
    require(total["records"]==843 and total["glyph_occurrences"]==37190 and total["prior_conflicts"]==total["audited_conflicts"]==67 and total["prior_retained"]==371,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"prior_sha256":plan["prior_sha256"],
            "prior_replay":"EXACT","geometry_pages":[list(k) for k in sorted(cache)],"totals":dict(total),"cohorts":cohorts,
            "source_partition":"EXACT","structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED",
            "adoption":"BLOCKED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("prior",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=run(a.pdf_root,a.prior)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({**result,"cohorts":{k:v["counts"] for k,v in result["cohorts"].items()}},sort_keys=True))

if __name__=="__main__":
    main()
