"""Replay R1D28 native graphs and add vector fraction hypotheses on held PDFs."""
import argparse
import json
from pathlib import Path
from collections import Counter
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.native_structure_pilot import PLAN as STRUCTURE
from verification.native_structure_graph import validate_structure
from verification.vector_fraction import read_drawings,associate
from verification.algorithm_search.math_structure import features
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from document.equation_detector import _lines
from reader.pdf_reader import PDFReader

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d29_local/vector_plan.json"


def run(root,prior_path):
    plan=json.loads(PLAN.read_text())
    require(digest(prior_path.read_bytes())==plan["prior_report_sha256"],"Structure report drift")
    prior=json.loads(prior_path.read_text())
    old_plan=json.loads(STRUCTURE.read_text())
    require(prior["plan_sha256"]==digest(STRUCTURE.read_bytes()),"Structure plan drift")
    require([[p["paper"],p["page"]] for p in prior["pages"]]==plan["pages"],"Pilot page roster drift")
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    totals=Counter()
    pages=[]
    all_ids=set()
    for row in prior["pages"]:
        ident,n=row["paper"],row["page"]
        r=sources[ident]
        path=root/r[1]
        require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6]==row["pdf_sha256"],"PDF source drift")
        reader=PDFReader()
        raw,detail=next((p,d) for p,d in reader.pages_with_detail(path) if p.number==n)
        x0,y0,x1,y1=raw.geometry.cropbox
        w,h=x1-x0,y1-y0
        require(raw.geometry.rotation==0,"Unsupported page rotation")
        ls=list(_lines(detail,w,h))
        glyphs={g.ref:g for l in ls for g in features(l.glyphs)}
        require(len(glyphs)==sum(len(l.glyphs) for l in ls),"Duplicate source glyph")
        page_id=digest(canonical([ident,n,r[6]]))
        inventory=read_drawings(path,n,w,h,page_id,plan["geometry"])
        counts=Counter(inventory["counts"])
        counts["paths"]=inventory["paths"]
        counts["graphs"]=len(row["graphs"])
        used=set()
        result=[]
        for graph in row["graphs"]:
            q={"candidate_id":graph["candidate_id"],"bbox_1000":graph["bbox_1000"],
               "glyph_refs":[ref for run in graph["runs"] for ref in run["glyph_refs"]]+graph["space_refs"]}
            require(q["candidate_id"] not in all_ids,"Duplicate graph identity")
            all_ids.add(q["candidate_id"])
            validate_structure(graph,q,glyphs,old_plan["geometry"])
            hs=associate(graph,glyphs,inventory["bars"],w,h,plan["geometry"])
            for hyp in hs:
                used.add(hyp["bar_id"])
                counts["fraction_hypotheses"]+=1
                counts["fraction_"+hyp["status"]]+=1
                for a in hyp["alternatives"]:
                    require(set(tuple(g) for side in ("numerator","denominator") for g in a[side]["glyph_refs"])<=set(map(tuple,q["glyph_refs"])),"Invented glyph")
            if hs:
                counts["graphs_with_vector_fraction"]+=1
                result.append({"candidate_id":q["candidate_id"],"prior_graph_sha256":digest(canonical(graph)),"hypotheses":hs})
        counts["unique_associated_bars"]=len(used)
        counts["annotations"]=row["annotations"]
        counts["matched"]=row["matched"]
        require(digest(path.read_bytes())==r[6],"PDF changed during audit")
        pages.append({"paper":ident,"page":n,"pdf_sha256":r[6],"page_id":page_id,"page_points":[w,h],
                      "prior_graph_replay":"EXACT","counts":dict(counts),"drawing_inventory":inventory,
                      "used_bar_ids":sorted(used),"candidate_relations":result})
        totals.update(counts)
    require(totals["graphs"]==756 and totals["matched"]==totals["annotations"]==22,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"prior_report_sha256":plan["prior_report_sha256"],
            "pages":pages,"totals":dict(totals),"source_replay":"EXACT","scope":"EXPOSED_THREE_PAGE_PILOT",
            "drawing_dependency":"MuPDF get_drawings; replace with own vector adapter in future",
            "effective_visibility":"NOT_EVALUATED","structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED",
            "adoption":"BLOCKED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "raw_pdf_export":False,"source_text_export":False,"external_acquisition":False,"default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("prior",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    r=run(a.pdf_root,a.prior)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!="pages"},sort_keys=True))

if __name__=="__main__":
    main()
