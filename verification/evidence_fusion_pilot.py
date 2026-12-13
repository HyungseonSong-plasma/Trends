"""Three-page frozen legacy region fusion; no annotation input to fusion."""
import argparse,json
from collections import Counter
from pathlib import Path
from hashlib import sha256
import pymupdf
from reader.pdf_reader import PDFReader
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from math_engine.observation_graph import build,proposals
from math_engine.evidence_fusion import FusionIndex
from math_engine.source import digest,require
from document.equation_detector import _lines
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers,references
from verification.reference_localization import match
from verification.spatial_graph_matrix import PLAN as SPATIAL
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d42_fix01_local/fusion_plan.json"

def run(root,legacy,spatial):
    plan=json.loads(PLAN.read_text())
    for p,k in ((legacy,"legacy_structure"),(spatial,"spatial")):
        require(sha256(p.read_bytes()).hexdigest()==plan["inputs"][k],"Pinned report drift")
    old=json.loads(legacy.read_text())
    current=json.loads(spatial.read_text())
    prior={(p["paper"],p["page"]):p for p in current["pages"]}
    corpus=json.loads(CORPUS.read_text())
    sources={r[0]:r for r in eligible_papers(corpus)}
    rules=json.loads(SPATIAL.read_text())["rules"]
    totals=Counter()
    pages=[]
    require([(p["paper"],p["page"]) for p in old["pages"]]==[("P013",9),("P014",13),("P015",4)],"Pilot page drift")
    for p in old["pages"]:
        ident,n=p["paper"],p["page"]
        source=sources[ident]
        path=root/source[1]
        sha=source[6]
        require(path.stat().st_size==source[5] and sha256(path.read_bytes()).hexdigest()==sha==p["pdf_sha256"],"PDF drift")
        with pymupdf.open(path) as doc:
            page=doc[n-1]
            bundle=integrate(page,sha)
            inp=bridge(bundle,rules)
            graph=build(inp,rules)
            qs=proposals(inp,graph)
            prev=prior[(ident,n)]
            require(inp.bundle_id==prev["bundle_sha256"] and digest(graph)==prev["graph_sha256"] and digest(qs)==prev["proposal_sha256"],"Spatial replay drift")
            legacy_glyphs={g.ref:g for l in _lines(PDFReader._detail(page),inp.width,inp.height) for g in l.glyphs}
            index=FusionIndex(inp,graph)
            rows=[]
            c=Counter()
            for legacy_graph in p["graphs"]:
                refs=tuple(tuple(r) for run in legacy_graph["runs"] for r in run["glyph_refs"])+tuple(tuple(r) for r in legacy_graph["space_refs"])
                require(set(refs)<=legacy_glyphs.keys(),"Legacy native roster drift")
                result=index.fuse(legacy_graph["candidate_id"],legacy_graph["bbox_1000"],refs)
                require(result["source_glyph_sha256"]==legacy_graph["source_glyph_sha256"] and len(refs)==legacy_graph["source_glyph_count"],"Legacy membership drift")
                require(digest(result)==digest(index.fuse(legacy_graph["candidate_id"],legacy_graph["bbox_1000"],refs)),"Fusion replay drift")
                result["prior_graph_sha256"]=digest(legacy_graph)
                rows.append(result)
                c.update(result["counts"])
                c["candidates"]+=1
                c["with_edges"]+=bool(result["projected_edges"])
                c["with_script_edges"]+=any(e["kind"] in ("UPPER","LOWER") for e in result["projected_edges"])
                c["with_rule_evidence"]+=bool(result["counts"]["path_leaves"])
            require(sha256(path.read_bytes()).hexdigest()==sha,"Source changed")
        require(len({r["candidate_id"] for r in rows})==len(rows)==p["counts"]["candidates"],"Candidate roster drift")
        # Reference data is read only after source-only fusion is complete.
        ref=references(corpus)[(ident,n)]
        require(ref["points"]==[inp.width,inp.height] and ref["rotation"]==0,"Reference frame drift")
        rs=[{"object_id":r["region_id"],"bbox":r["bbox_1000"]} for r in ref["refs"]]
        before=[{"object_id":g["candidate_id"],"bbox":g["bbox_1000"]} for g in p["graphs"]]
        after=[{"object_id":g["candidate_id"],"bbox":g["bbox_1000"]} for g in rows]
        require(before==after,"Legacy region drift")
        a,z=match(rs,before),match(rs,after)
        require(a==z and a["tp"]==p["matched"],"Draft match drift")
        c.update(draft_references=len(rs),draft_matched=z["tp"],lost_draft_matches=0)
        totals.update(c)
        pages.append({"paper":ident,"page":n,"pdf_sha256":sha,"graph_sha256":digest(graph),"counts":dict(c),"records":rows})
    require(totals["candidates"]==756 and totals["raw_leaves"]==34528 and totals["draft_references"]==totals["draft_matched"]==22,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":sha256(PLAN.read_bytes()).hexdigest(),"totals":dict(totals),"pages":pages,
            "legacy_region_replay":"EXACT_FROZEN_ROSTER","graph_replay":"EXACT_THREE_PAGES","structure_accuracy":"NOT_EVALUATED",
            "semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED","full_matrix":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("root","legacy","spatial"):p.add_argument(n,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=run(a.root,a.legacy,a.spatial)
    with a.output.open("x") as f:json.dump(result,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({**result,"pages":[{k:v for k,v in p.items() if k!="records"} for p in result["pages"]]},sort_keys=True))
if __name__=="__main__":main()
