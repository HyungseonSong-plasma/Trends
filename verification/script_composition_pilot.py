"""Replay immutable R1D36 composition records and measure shared-base repair."""
import argparse
import json
from pathlib import Path
from collections import Counter
from verification.script_composition import replay
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d37_local/script_plan.json"

def run(prior):
    plan=json.loads(PLAN.read_text())
    require(digest(prior.read_bytes())==plan["prior_sha256"],"Pinned prior drift")
    old=json.loads(prior.read_text())
    cohorts={}
    total=Counter()
    for name,cohort in old["cohorts"].items():
        pages=[]
        counts=Counter()
        for page in cohort["pages"]:
            rows=[]
            c=Counter()
            for record in page["records"]:
                row=replay(record)
                require(canonical(row)==canonical(replay(record)),"Deterministic replay drift")
                rows.append(row)
                c.update(records=1,glyph_occurrences=row["source_glyph_count"],original_regions=len(row["original_regions"]),
                         normalized_regions=len(row["regions"]),merged_pairs=len(row["normalization_links"]),
                         normalization_abstentions=len(row["normalization_abstentions"]),
                         represented_originals=len(row["represented_original_ids"]),recovered_originals=len(row["recovered_original_ids"]),
                         lost_originals=len(row["lost_original_ids"]),unresolved_regions=len(row["unresolved_region_ids"]),
                         conflicts=len(row["conflicts"]),nested_edges=len(row["parent_edges"]),forest_roots=len(row["forest"]),
                         residual_glyph_occurrences=len(row["residual_glyph_refs"]))
                ids=set(row["represented_original_ids"])
                c.update("represented_"+r["kind"] for r in row["original_regions"] if r["id"] in ids)
                c.update("unrepresented_"+r["kind"] for r in row["original_regions"] if r["id"] not in ids)
                c.update("recovered_"+r["kind"] for r in row["original_regions"] if r["id"] in row["recovered_original_ids"])
                c.update("lost_"+r["kind"] for r in row["original_regions"] if r["id"] in row["lost_original_ids"])
                c["retained_merged_layouts"]+=sum(l["merged_id"] not in row["unresolved_region_ids"] for l in row["normalization_links"])
                c["records_with_nesting"]+=bool(row["parent_edges"])
                c["records_with_forest"]+=bool(row["forest"])
            counts.update(c)
            pages.append({"paper":page["paper"],"page":page["page"],"pdf_sha256":page["pdf_sha256"],"counts":dict(c),"records":rows})
        require(counts["records"]==cohort["counts"]["records"] and counts["glyph_occurrences"]==cohort["counts"]["glyph_occurrences"],"Cohort drift")
        require(counts["represented_originals"]==counts["original_regions"]-cohort["counts"]["unresolved_regions"]+counts["recovered_originals"]-counts["lost_originals"],"Original region accounting drift")
        counts["composed_glyph_occurrences"]=counts["glyph_occurrences"]-counts["residual_glyph_occurrences"]
        total.update(counts)
        cohorts[name]={"counts":dict(counts),"pages":pages}
    require(total["records"]==843 and total["glyph_occurrences"]==37190 and total["original_regions"]==521,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"prior_sha256":plan["prior_sha256"],
            "input_replay":"EXACT_PRIOR_COMPOSITION","source_partition":"EXACT","cohorts":cohorts,"totals":dict(total),
            "pdf_reextraction":"NOT_EVALUATED","structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED",
            "adoption":"BLOCKED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("prior",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    result=run(a.prior)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({**result,"cohorts":{k:v["counts"] for k,v in result["cohorts"].items()}},sort_keys=True))

if __name__=="__main__":
    main()
