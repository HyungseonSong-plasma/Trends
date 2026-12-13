"""Replay pinned source hypotheses and produce reversible partial layout records."""
import argparse
import json
from pathlib import Path
from collections import Counter
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.vector_fraction_pilot import run as replay_vectors
from verification.fraction_hierarchy import build
from verification.algorithm_search.math_structure import features
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from document.equation_detector import _lines
from reader.pdf_reader import PDFReader

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d30_local/hierarchy_plan.json"


def run(root,structure,vector):
    plan=json.loads(PLAN.read_text())
    require(digest(structure.read_bytes())==plan["structure_sha256"] and digest(vector.read_bytes())==plan["vector_sha256"],"Prior report digest drift")
    original=json.loads(structure.read_text())
    prior=json.loads(vector.read_text())
    require(canonical(replay_vectors(root,structure))==canonical(prior),"Vector hypothesis replay drift")
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    counts=Counter()
    all_bars=set()
    preferred_bars=set()
    pages=[]
    for s,v in zip(original["pages"],prior["pages"],strict=True):
        ident,n=s["paper"],s["page"]
        require((ident,n)==(v["paper"],v["page"]),"Page identity drift")
        r=sources[ident]
        path=root/r[1]
        require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6]==s["pdf_sha256"]==v["pdf_sha256"],"Source drift")
        raw,detail=next((p,d) for p,d in PDFReader().pages_with_detail(path) if p.number==n)
        x,y,X,Y=raw.geometry.cropbox
        ls=list(_lines(detail,X-x,Y-y))
        gm={g.ref:g for l in ls for g in features(l.glyphs)}
        require(len(gm)==sum(len(l.glyphs) for l in ls),"Duplicate page glyph")
        bars={b["id"]:b for b in v["drawing_inventory"]["bars"]}
        hypotheses={q["candidate_id"]:q for q in v["candidate_relations"]}
        require(len(hypotheses)==len(v["candidate_relations"]),"Duplicate vector candidate")
        rows=[]
        c=Counter()
        for graph in s["graphs"]:
            q=hypotheses.get(graph["candidate_id"])
            if q:
                require(q["prior_graph_sha256"]==digest(canonical(graph)),"Prior graph drift")
            hs=q["hypotheses"] if q else []
            record=build(graph,hs,bars,gm,plan["metrics"])
            require(canonical(record)==canonical(build(graph,hs,bars,gm,plan["metrics"])),"Hierarchy deterministic replay drift")
            rows.append(record)
            c.update(graphs=1,glyph_occurrences=record["source_glyph_count"],unassigned_glyph_occurrences=len(record["unassigned_glyph_refs"]))
            for f in record["fractions"]:
                all_bars.add(f["bar_id"])
                c["fraction_occurrences"]+=1
                c[f["status"]]+=1
                c["original_side_alternatives"]+=2*len(next(h["alternatives"] for h in hs if h["id"]==f["hypothesis_id"]))
                c["expanded_unique_side_options"]+=sum(len(a["options"]) for a in f["sides"].values())
                for side in f["sides"].values():
                    c["preferred_sides"]+=side["selected_refs"] is not None
                    c["script_expanded_side_options"]+=sum(any(x["script_hypothesis_ids"] for x in o["sources"]) for o in side["options"])
                if f["layout"]:
                    preferred_bars.add(f["bar_id"])
        require(hypotheses.keys()<={q["candidate_id"] for q in rows},"Missing graph hypothesis")
        require(digest(path.read_bytes())==r[6],"PDF changed during analysis")
        counts.update(c)
        pages.append({"paper":ident,"page":n,"pdf_sha256":r[6],"counts":dict(c),"records":rows})
    require(counts["graphs"]==756 and counts["fraction_occurrences"]==11 and len(all_bars)==2,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"source_replay":"EXACT",
            "pages":pages,"totals":dict(counts),"unique_associated_bars":len(all_bars),
            "unique_bars_with_preferred_layout":len(preferred_bars),"scope":"EXPOSED_THREE_PAGE_PILOT",
            "structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED",
            "generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","external_acquisition":False,
            "raw_pdf_export":False,"source_text_export":False,"default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("pdf_root","structure","vector"):
        p.add_argument(n,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=run(a.pdf_root,a.structure,a.vector)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))

if __name__=="__main__":
    main()
