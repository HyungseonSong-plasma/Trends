"""Bounded 5/5/3 inventory with resumable page checkpoints; no raw source export."""
import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
import pymupdf
from reader.page_ir_adapter import adapt
from document.equation_detector import _lines
from reader.pdf_reader import PDFReader
from math_engine.source import canonical,digest,require
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d40_local/adapter_plan.json"
GROUPS={"A":("P001","P004","P007","P013","P015"),"B":("P002","P003","P005","P010","P012"),"C":("P006","P011","P014")}
PRIOR_SHA="2e7a1673ea16fdb19f9eeaf402db0c7e11d5a267de94d3ec7dc71856ff85eb8e"

def inputs(prior):
    require(sha256(prior.read_bytes()).hexdigest()==PRIOR_SHA,"Prior inventory drift")
    rows={(p["paper"],p["page"]):p for p in json.loads(prior.read_text())["inventory_pages"]}
    papers=eligible_papers(json.loads(CORPUS.read_text()))
    expected={(r[0],n) for r in papers for n in range(1,r[4]+1)}
    require(set(rows)==expected and len(expected)==316,"Inventory roster drift")
    require({p for g in GROUPS.values() for p in g}=={r[0] for r in papers},"Group roster drift")
    return papers,rows

def context():
    root=Path(__file__).resolve().parent.parent
    paths=[PLAN,Path(__file__),root/"reader/page_ir_adapter.py",*sorted((root/"math_engine").glob("*.py"))]
    return digest([p.read_bytes().hex() for p in paths]+[pymupdf.VersionBind,PRIOR_SHA])

def validate_row(row,key,prior,ctx):
    require(row["context"]==ctx and (row["paper"],row["page"])==key and row["pdf_sha256"]==prior["pdf_sha256"],"Checkpoint identity drift")
    require(row["legacy_native_glyphs"]==prior["native_glyph_count"] and row["replay"]=="EXACT","Checkpoint legacy or replay drift")
    c=Counter(row["counts"])
    require(c["trace_glyph_occurrences"]==c["glyphs"]+c["rejected_glyph_geometry"],"Glyph accounting")
    require(c["drawing_occurrences"]==c["retained_drawings"]+c["rejected_drawing_geometry"],"Drawing accounting")
    require(c["image_occurrences"]==c["retained_images"]+c["rejected_image_geometry"],"Image accounting")
    require(c["glyphs"]==c["font_link_known"]+c["font_link_no_exact_name"]+c["font_link_ambiguous"],"Font accounting")

def run(root,prior,out,group,limit):
    papers,old=inputs(prior)
    ctx=context()
    out.mkdir(parents=True,exist_ok=True)
    added=0
    for ident,name,version,role,count,size,sha in papers:
        if ident not in GROUPS[group]:
            continue
        path=root/name
        require(path.stat().st_size==size and sha256(path.read_bytes()).hexdigest()==sha,"Source PDF drift")
        with pymupdf.open(path) as doc:
            require(len(doc)==count and doc.is_pdf and not doc.needs_pass,"Invalid PDF roster")
            for page in doc:
                n=page.number+1
                key=(ident,n)
                dest=out/f"{ident}-{n:04d}.json"
                if dest.exists():
                    row=json.loads(dest.read_text())
                    validate_row(row,key,old[key],ctx)
                    continue
                if added>=limit:
                    break
                a=adapt(page,sha)
                first=a.page.id
                second=adapt(page,sha)
                require(first==second.page.id and a.counts==second.counts,"Page IR replay drift")
                detail=PDFReader._detail(page)
                legacy=sum(len(l.glyphs) for l in _lines(detail,page.cropbox.width,page.cropbox.height))
                row={"context":ctx,"paper":ident,"page":n,"group":group,"pdf_sha256":sha,"snapshot_id":a.page.snapshot.id,
                     "page_ir_sha256":first,"counts":dict(a.counts),"legacy_native_glyphs":legacy,"replay":"EXACT"}
                validate_row(row,key,old[key],ctx)
                tmp=dest.with_suffix(".tmp")
                tmp.write_bytes(canonical(row))
                tmp.replace(dest)
                added+=1
        require(sha256(path.read_bytes()).hexdigest()==sha,"Source changed")
        if added>=limit:
            break
    print(json.dumps({"group":group,"new_pages":added,"checkpoint_pages":len(list(out.glob("*.json")))},sort_keys=True))

def merge(prior,out,report):
    papers,old=inputs(prior)
    ctx=context()
    rows=[]
    for p in sorted(out.glob("*.json")):
        row=json.loads(p.read_text())
        k=(row["paper"],row["page"])
        require(p.name==f"{k[0]}-{k[1]:04d}.json" and k in old,"Unknown checkpoint")
        validate_row(row,k,old[k],ctx)
        rows.append(row)
    require(len({(p["paper"],p["page"]) for p in rows})==len(rows),"Duplicate checkpoint")
    groups={}
    for g,ids in GROUPS.items():
        rs=[p for p in rows if p["paper"] in ids]
        c=Counter()
        for p in rs:
            c.update(p["counts"])
            c["legacy_native_glyphs"]+=p["legacy_native_glyphs"]
            c["pages"]+=1
            c["pages_trace_count_differs"]+=p["counts"]["trace_glyph_occurrences"]!=p["legacy_native_glyphs"]
        groups[g]=dict(c)
    c=Counter()
    for v in groups.values():c.update(v)
    result={"revision":"R1D40-PAGE-IR-ADAPTER","context":ctx,"complete":len(rows)==316,"groups":groups,"totals":dict(c),
            "page_evidence_sha256":digest(rows),"pages":rows,"pdf_backend":"PyMuPDF "+pymupdf.VersionBind,
            "extraction_fidelity":"NOT_EVALUATED","structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED",
            "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False,"final_holdout":"NOT_EVALUATED"}
    with report.open("x") as f:json.dump(result,f,sort_keys=True,separators=(",",":"))
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("prior",type=Path)
    p.add_argument("checkpoints",type=Path)
    p.add_argument("--group",choices=GROUPS)
    p.add_argument("--limit",type=int,default=12)
    p.add_argument("--merge",type=Path)
    a=p.parse_args()
    if a.merge:merge(a.prior,a.checkpoints,a.merge)
    else:run(a.pdf_root,a.prior,a.checkpoints,a.group,a.limit)

if __name__=="__main__":main()
