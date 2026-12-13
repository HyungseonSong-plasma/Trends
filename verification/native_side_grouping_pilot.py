"""Replay R1D30 and construct native-line composite fraction hypotheses."""
import argparse
import json
from pathlib import Path
from collections import Counter,defaultdict
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.fraction_hierarchy_pilot import run as replay_hierarchy
from verification.native_side_grouping import build
from verification.algorithm_search.math_structure import features
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from document.equation_detector import _lines
from reader.pdf_reader import PDFReader

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d31_local/grouping_plan.json"

def run(root,structure,vector,prior_path):
    plan=json.loads(PLAN.read_text())
    for path,key in ((structure,"structure_sha256"),(vector,"vector_sha256"),(prior_path,"prior_report_sha256")):
        require(digest(path.read_bytes())==plan[key],"Pinned input drift")
    original=json.loads(structure.read_text())
    vectors=json.loads(vector.read_text())
    prior=json.loads(prior_path.read_text())
    require(canonical(replay_hierarchy(root,structure,vector))==canonical(prior),"Prior hierarchy replay drift")
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    totals=Counter()
    bar_groups=defaultdict(set)
    bar_counts=Counter()
    pages=[]
    for s,v,p in zip(original["pages"],vectors["pages"],prior["pages"],strict=True):
        ident,n=s["paper"],s["page"]
        require((ident,n)==(v["paper"],v["page"])==(p["paper"],p["page"]),"Page identity drift")
        r=sources[ident]
        path=root/r[1]
        require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6]==s["pdf_sha256"]==v["pdf_sha256"]==p["pdf_sha256"],"PDF identity drift")
        raw,detail=next((a,b) for a,b in PDFReader().pages_with_detail(path) if a.number==n)
        x,y,X,Y=raw.geometry.cropbox
        ls=list(_lines(detail,X-x,Y-y))
        gm={g.ref:g for l in ls for g in features(l.glyphs)}
        require(len(gm)==sum(len(l.glyphs) for l in ls),"Duplicate glyph identity")
        bars={b["id"]:b for b in v["drawing_inventory"]["bars"]}
        hyp={a["candidate_id"]:a for a in v["candidate_relations"]}
        records=[]
        counts=Counter()
        for graph,old in zip(s["graphs"],p["records"],strict=True):
            require(graph["candidate_id"]==old["candidate_id"] and digest(canonical(graph))==old["prior_graph_sha256"],"Prior graph identity drift")
            a=hyp.get(graph["candidate_id"])
            hs=a["hypotheses"] if a else []
            out=build(graph,hs,bars,gm,plan["geometry"])
            require(canonical(out)==canonical(build(graph,hs,bars,gm,plan["geometry"])),"Composite deterministic replay drift")
            records.append(out)
            counts.update(graphs=1,glyph_occurrences=out["source_glyph_count"],unassigned_glyph_occurrences=len(out["unassigned_glyph_refs"]))
            for row in out["fractions"]:
                counts["fraction_occurrences"]+=1
                counts[row["status"]]+=1
                for side in row["sides"].values():
                    counts["native_line_groups"]+=len(side["groups"])
                    counts["excluded_groups"]+=sum(bool(g["excluded_reasons"]) for g in side["groups"])
                    counts["selected_sides"]+=side["selected_refs"] is not None
                bar_counts[row["bar_id"]]+=1
                if row["layout"]:
                    bar_groups[row["bar_id"]].add(canonical([row["sides"]["numerator"]["selected_refs"],row["sides"]["denominator"]["selected_refs"]]))
        require(hyp.keys()<={q["candidate_id"] for q in records},"Missing vector hypothesis")
        require(digest(path.read_bytes())==r[6],"PDF changed during analysis")
        totals.update(counts)
        pages.append({"paper":ident,"page":n,"pdf_sha256":r[6],"counts":dict(counts),"records":records})
    require(totals["graphs"]==756 and totals["fraction_occurrences"]==11 and len(bar_counts)==2,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"source_replay":"EXACT","pages":pages,
            "totals":dict(totals),"unique_associated_bars":len(bar_counts),"unique_bars_with_composite_layout":len(bar_groups),
            "per_bar":[{"bar_id":b,"occurrences":n,"distinct_composite_memberships":len(bar_groups[b])} for b,n in sorted(bar_counts.items())],
            "scope":"EXPOSED_THREE_PAGE_PILOT","structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED",
            "adoption":"BLOCKED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("pdf_root","structure","vector","prior"):
        p.add_argument(n,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=run(a.pdf_root,a.structure,a.vector,a.prior)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))

if __name__=="__main__":
    main()
