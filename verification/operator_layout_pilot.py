"""Existing corpus operator inventory, exact pilot replay and source-only windows."""
import argparse
import json
from collections import Counter
from pathlib import Path
from document.equation_detector import _lines
from reader.pdf_reader import PDFReader
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.native_structure_pilot import PLAN as STRUCTURE
from verification.native_side_grouping_pilot import run as replay_grouping
from verification.operator_layout import analyze,identity,family,window
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d32_local/operator_plan.json"

def glyph_map(raw,detail):
    x,y,X,Y=raw.geometry.cropbox
    require(raw.geometry.rotation==0,"Unsupported rotated page")
    ls=list(_lines(detail,X-x,Y-y))
    gm={g.ref:g for l in ls for g in l.glyphs}
    require(len(gm)==sum(len(l.glyphs) for l in ls),"Duplicate glyph")
    return gm,X-x,Y-y

def count_ops(records):
    t=Counter()
    for r in records:
        for op in r["operators"]:
            t["operator_occurrences"]+=1
            t[op["operator_kind"]]+=1
            if "limits" in op:
                for side,a in op["limits"].items():
                    t[side+"_"+a["status"]]+=1
            else:
                t["root_"+op["right_neighbor"]["status"]]+=1
    return t

def run(root,structure,vector,hierarchy,grouping):
    plan=json.loads(PLAN.read_text())
    for path,key in ((structure,"structure_sha256"),(vector,"vector_sha256"),(hierarchy,"hierarchy_sha256"),(grouping,"grouping_sha256")):
        require(digest(path.read_bytes())==plan[key],"Pinned report drift")
    original=json.loads(structure.read_text())
    grouped=json.loads(grouping.read_text())
    require(canonical(replay_grouping(root,structure,vector,hierarchy))==canonical(grouped),"R1D31 exact replay drift")
    ops=plan["operators"]
    c=plan["geometry"]
    sc=json.loads(STRUCTURE.read_text())["geometry"]
    papers=eligible_papers(json.loads(CORPUS.read_text()))
    refs={(p["paper"],p["page"]):(p,g) for p,g in zip(original["pages"],grouped["pages"],strict=True)}
    inventory=[]
    pilots=[]
    windows=[]
    first={}
    source_counts=Counter()
    pilot_counts=Counter()
    window_counts=Counter()
    window_anchor_counts=Counter()
    for ident,name,version,role,count,size,sha in papers:
        path=root/name
        require(path.stat().st_size==size and digest(path.read_bytes())==sha,"PDF identity drift")
        for raw,detail in PDFReader().pages_with_detail(path):
            n=raw.number
            gm,w,h=glyph_map(raw,detail)
            key=(ident,n)
            page_id=digest(canonical([ident,n,sha]))
            anchors=[g for g in gm.values() if identity(g.text,ops)]
            counts=Counter(identity(g.text,ops) for g in anchors)
            source_counts.update(counts)
            inventory.append({"paper":ident,"page":n,"pdf_sha256":sha,"counts":dict(counts),"native_glyph_count":len(gm)})
            new=[]
            for f in sorted({family(k) for k in counts}):
                if f not in first:
                    first[f]=[ident,n]
                    new.append(f)
            if new:
                local=[]
                for a in sorted(anchors,key=lambda g:g.ref):
                    r=window(a,gm,page_id,w,h,ops,c,sc)
                    require(canonical(r)==canonical(window(a,gm,page_id,w,h,ops,c,sc)),"Window deterministic replay drift")
                    local.append(r)
                    window_anchor_counts[identity(a.text,ops)]+=1
                window_counts.update(count_ops([r["analysis"] for r in local]))
                windows.append({"paper":ident,"page":n,"pdf_sha256":sha,"first_families":new,"windows":local})
            if key in refs:
                p,g=refs[key]
                require(p["pdf_sha256"]==g["pdf_sha256"]==sha,"Pilot source drift")
                records=[]
                for graph,prior in zip(p["graphs"],g["records"],strict=True):
                    require(prior["candidate_id"]==graph["candidate_id"] and prior["prior_graph_sha256"]==digest(canonical(graph)),"Prior graph drift")
                    r=analyze(graph,gm,ops,c)
                    require(canonical(r)==canonical(analyze(graph,gm,ops,c)),"Operator deterministic replay drift")
                    r["fraction_record_sha256"]=digest(canonical(prior))
                    records.append(r)
                counts=count_ops(records)
                counts["graphs"]=len(records)
                counts["glyph_occurrences"]=sum(r["source_glyph_count"] for r in records)
                counts["unique_operator_refs"]=len({tuple(o["operator_ref"]) for r in records for o in r["operators"]})
                pilot_counts.update(counts)
                pilots.append({"paper":ident,"page":n,"pdf_sha256":sha,"counts":dict(counts),"records":records})
        require(digest(path.read_bytes())==sha,"Source changed during inventory")
    require(len(inventory)==316 and len({(p["paper"],p["page"]) for p in inventory})==316,"Inventory denominator drift")
    require(pilot_counts["graphs"]==756 and pilot_counts["glyph_occurrences"]==34528,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"source_replay":"EXACT",
            "inventory_pages":inventory,"inventory_counts":dict(source_counts),"first_family_pages":first,
            "pilot_pages":pilots,"pilot_counts":dict(pilot_counts),"source_windows":windows,
            "window_counts":dict(window_counts),"window_anchor_counts":dict(window_anchor_counts),
            "scope":"EXPOSED_EXISTING_CORPUS_SOURCE_INVENTORY_AND_LAYOUT_PILOT",
            "drawing_dependency":"MuPDF native glyph adapter; replace with own engine in future",
            "structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED",
            "generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED","external_acquisition":False,
            "raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("pdf_root","structure","vector","hierarchy","grouping"):
        p.add_argument(n,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    r=run(a.pdf_root,a.structure,a.vector,a.hierarchy,a.grouping)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ("inventory_pages","pilot_pages","source_windows")},sort_keys=True))

if __name__=="__main__":
    main()
