"""Pinned prior replay with local native-line side evidence."""
import argparse,json
from pathlib import Path
from hashlib import sha256
from collections import Counter
import pymupdf
from reader.glyph_evidence import integrate
from math_engine.side_order_evidence import improve,native_pairs
from math_engine.source import canonical,digest,require
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d43_fix01_local/side_plan.json"

def run(root,fusion,prior):
    plan=json.loads(PLAN.read_text())
    require(sha256(fusion.read_bytes()).hexdigest()==plan["fusion_sha256"] and sha256(prior.read_bytes()).hexdigest()==plan["prior_sha256"],"Pinned report drift")
    a=json.loads(fusion.read_text())
    z=json.loads(prior.read_text())
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    total=Counter()
    pages=[]
    distinct=set()
    for page,old in zip(a["pages"],z["pages"],strict=True):
        ident,n=page["paper"],page["page"]
        require((ident,n,page["pdf_sha256"])==(old["paper"],old["page"],old["pdf_sha256"]),"Page roster drift")
        src=sources[ident]
        path=root/src[1]
        sha=src[6]
        require(path.stat().st_size==src[5] and sha256(path.read_bytes()).hexdigest()==sha==page["pdf_sha256"],"PDF drift")
        with pymupdf.open(path) as doc:
            bundle=integrate(doc[n-1],sha)
            raw={"R:"+g.id:g for g in bundle.raw}
            pairs=native_pairs(raw)
            bundle_id=bundle.id
        require(sha256(path.read_bytes()).hexdigest()==sha,"PDF changed")
        c=Counter()
        rows=[]
        for rec,prev in zip(page["records"],old["records"],strict=True):
            require(rec["candidate_id"]==prev["candidate_id"] and rec["bundle_id"]==bundle_id,"Candidate or bundle drift")
            out=improve(rec,raw,pairs)
            require(out["prior_parse_sha256"]==digest(prev),"Prior parse replay drift")
            require(canonical(out)==canonical(improve(rec,raw,pairs)),"Augmentation replay drift")
            counts=out["result"]["counts"]
            require(all(counts[k]==prev["counts"][k] for k in ("raw_leaves","path_leaves","source_leaves")),"Leaf roster drift")
            require(counts["structured_leaves"]+counts["residual_leaves"]==counts["source_leaves"],"Source partition drift")
            c.update(counts)
            c["records"]+=1
            c["with_layout"]+=bool(counts["layout_nodes"])
            c["with_nesting"]+=bool(counts["nested_edges"])
            c["added_evidence"]+=len(out["added_evidence"])
            c["retained_added_evidence"]+=len(out["added_evidence"]) if not out["rollback"] else 0
            c["augmented_records"]+=bool(out["added_evidence"])
            c["rollbacks"]+=out["rollback"]
            c.update("diagnostic_"+x["kind"] for x in out["result"]["unresolved"])
            for alt in out["result"]["forest"].alternatives:
                for node in alt.nodes:
                    if node.kind=="FRACTION_LAYOUT":
                        distinct.add((ident,n,node.node_id))
            rows.append(out)
        total.update(c)
        pages.append({"paper":ident,"page":n,"pdf_sha256":sha,"counts":dict(c),"records":tuple(rows)})
    require(total["records"]==756 and total["raw_leaves"]==34528 and total["path_leaves"]==11,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":sha256(PLAN.read_bytes()).hexdigest(),"totals":dict(total),
        "distinct_rule_hypotheses":tuple(sorted(distinct)),"pages":tuple(pages),"source_partition":"EXACT",
        "prior_replay":"EXACT","prior_layout_membership_loss":0,"structure_accuracy":"NOT_EVALUATED","fraction_extent":"NOT_EVALUATED",
        "semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED","full_matrix":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
        "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","fusion","prior"):p.add_argument(k,type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    out=run(a.root,a.fusion,a.prior)
    with a.output.open("xb") as f:f.write(canonical(out))
    print(json.dumps({**out,"pages":[{k:v for k,v in p.items() if k!="records"} for p in out["pages"]]},sort_keys=True))
if __name__=="__main__":main()
