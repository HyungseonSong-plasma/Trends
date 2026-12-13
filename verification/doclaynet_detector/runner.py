"""Run frozen candidate generators without exposing reference annotations to them."""
import argparse
import hashlib
import json
import time
import zipfile
from pathlib import Path
from collections import Counter

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN
from verification.doclaynet_reference.runner import canonical,digest
from verification.reference_review import normalize
from verification.recall_screening.screen import generate,passes

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d14/detector_plan.json"


def load_manifest(archive,plan):
    spec=plan["reference_artifact"]
    require(digest(archive.read_bytes())==spec["sha256"],"Archive digest mismatch")
    with zipfile.ZipFile(archive) as z:
        require(z.namelist().count("reference-manifest.json")==1,"Manifest member mismatch")
        require(z.getinfo("reference-manifest.json").file_size<50_000_000,"Manifest too large")
        m=json.loads(z.read("reference-manifest.json"))
    require(digest(canonical(m))==spec["manifest_sha256"],"Manifest digest mismatch")
    require(m["adoption"]=="BLOCKED" and m["scope"]=="DEVELOPMENT_ONLY","Unexpected reference scope")
    require(len(m["pages"])==60 and len(m["regions"])==84,"Reference scope drift")
    require(len(m["quarantined_rows"])==39,"Quarantine drift")
    require(Counter(p["role"] for p in m["pages"])=={"positive":30,"negative":30},"Page roles drift")
    require(len({p["page_id"] for p in m["pages"]})==60,"Duplicate page ID")
    return m


def source_page(path,opaque_id):
    """Same source feature pipeline as G1; no annotation argument."""
    from document.equation_detector import _lines,_LABEL,_WORD,_FUNCTIONS
    from document.equation_label_seeds import _detect_verified
    from document.equation_unicode_labels import _PATTERN
    from document.integrated_parser import IntegratedParser
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from verification.equation_residual_trace import page_context
    from verification.algorithm_search.search import Line,SourcePage
    from verification.algorithm_search.math_structure import features
    parser=IntegratedParser()
    inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
    raw=tuple(p for p,_,_ in inp)
    require(len(raw)==1,"Expected single-page source")
    doc,_,e=parser.parse("structure-"+opaque_id,"raw-"+opaque_id,raw,inp)
    conf=parser.configuration()
    snap=e.verify(doc,raw,conf,_snapshot=True)
    _,tables=_detect_verified(doc,raw,snap)
    p=raw[0]
    rec=snap.pages[0]
    sha=snap.manifest["page_sha256"][0]
    x0,y0,x1,y1=p.geometry.cropbox
    w,h=x1-x0,y1-y0
    require(p.geometry.rotation==0 and w>0 and h>0,"Unsupported source geometry")
    lines=tuple(_lines(rec["detail"],w,h))
    blocked=page_context(doc,p,rec,sha,tables,lines)
    compact=[]
    for l in lines:
        label=_PATTERN.fullmatch(l.text.strip())
        suffix=_LABEL.search(l.text)
        text=l.text[:suffix.start()] if suffix else l.text
        val=label or suffix
        compact.append(Line(l.ref,l.bbox,frozenset(g.ref for g in l.glyphs),
            val[1].replace("∗","*") if val else None,bool(label),
            sum(x.casefold() not in _FUNCTIONS for x in _WORD.findall(text)),
            any(c in text for c in "=∑∫≤≥≠≈"),any(c in text for c in "=∑∫≤≥≠≈→↔√∂±×÷"),
            l.ref in blocked,features(l.glyphs)))
    gutter=rec["semantic"]["physical"]["segmentation"]["layout"]["gutter"]
    return SourcePage(opaque_id,p.number,w,h,tuple(gutter) if gutter is not None else None,tuple(compact),(),())


def candidates(page,config):
    pool,keys,fs=generate(page)
    require(len(keys)==len(fs),"Candidate feature count mismatch")
    output=[]
    for i,(key,f) in enumerate(zip(keys,fs,strict=True)):
        item=pool.items[key]
        kept=all(passes(f,k,v) for k,v in config.items() if k!="id")
        box=normalize(key[1],page.width,page.height)
        line_ids=item["lines"]
        # Source provenance only: native refs, not raw characters or labels.
        line_refs=[page.lines[j].ref for j in sorted(line_ids)]
        glyph_refs=sorted({g for j in line_ids for g in page.lines[j].glyphs})
        output.append({"candidate_id":digest(canonical([page.paper,i,box,line_refs])),
                       "bbox_1000":box,"line_refs":line_refs,"glyph_refs":glyph_refs,
                       "stages":["D3","D4"] if kept else ["D3"]})
    require(len({r["candidate_id"] for r in output})==len(output),"Duplicate candidate ID")
    return output


def detect_pdf(pdf_bytes,opaque_id,config,path):
    import pymupdf
    with pymupdf.open(stream=pdf_bytes,filetype="pdf") as doc:
        require(len(doc)==1,"Expected single-page PDF")
        p=doc[0]
        require(p.rotation==0 and all(abs(v)<1e-6 for v in p.cropbox_position),"Unsupported PDF frame")
    path.write_bytes(pdf_bytes)
    try:
        start=time.perf_counter()
        page=source_page(path,opaque_id)
        output=candidates(page,config)
        elapsed=time.perf_counter()-start
        return {"page_id":opaque_id,"pdf_sha256":digest(pdf_bytes),"native_lines":len(page.lines),
                "points":[page.width,page.height],"D3":len(output),
                "D4":sum("D4" in q["stages"] for q in output),"elapsed_seconds":elapsed,
                "candidates":output}
    finally:
        path.unlink()


def run(archive,root):
    import pyarrow.parquet as pq
    plan=json.loads(PLAN.read_text())
    previous=json.loads(SHARD_PLAN.read_text())
    manifest=load_manifest(archive,plan)
    config=plan["controls"]["D4"]
    g1=json.loads((PLAN.parents[1]/"rev04e05z_g1/evaluation_plan.json").read_text())
    require(config==g1["controls"]["D4"],"Frozen D4 configuration drift")
    root.mkdir(parents=True,exist_ok=False)
    wanted={(p["shard"],p["row"]):p for p in manifest["pages"]}
    require(len(wanted)==60,"Duplicate sample locator")
    excluded={(q["shard"],q["row"]) for q in manifest["quarantined_rows"]}
    require(not set(wanted)&excluded,"Quarantined source entered scope")
    seen=set()
    report=[]
    source_pins=[]
    for spec in previous["shards"]:
        path=spec["path"]
        require(path.startswith("data/train-"),"Nontraining source forbidden")
        local=root/Path(path).name
        size=download(resolve(previous["source"],spec),local,spec["sha256"],spec["bytes"])
        require(size==spec["bytes"],"Shard byte count mismatch")
        source_pins.append({"path":path,"sha256":spec["sha256"],"bytes":size})
        for idx,row in enumerate(rows(pq.ParquetFile(local),["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            key=(path,idx)
            if key not in wanted:
                continue
            p=wanted[key]
            require(key not in seen,"Duplicate replay")
            seen.add(key)
            m=row["metadata"]
            require(m["page_hash"]==p["page_hash"] and m["doc_category"]=="scientific_articles","Page identity mismatch")
            require(digest(row["pdf"])==p["pdf_sha256"],"PDF digest mismatch")
            require(not bounds_diagnostics(row),"Source bounds invalid")
            require(row["category_id"].count(3)==len(p["formula_region_ids"]),"Reference roster drift")
            # Do not pass source annotations, labels, role or reference geometry.
            report.append(detect_pdf(row["pdf"],p["page_id"],config,root/"source.pdf"))
        local.unlink()
    require(seen==set(wanted),"Incomplete source replay")
    require(len(report)==60,"Candidate page count drift")
    require(all(p["D4"]<=p["D3"] for p in report),"D4 subset count invalid")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),
            "reference_manifest_sha256":plan["reference_artifact"]["manifest_sha256"],
            "source_pins":source_pins,"pages":report,"page_count":len(report),
            "D3_candidates":sum(p["D3"] for p in report),"D4_candidates":sum(p["D4"] for p in report),
            "config":config,"scope":"SOURCE_ONLY_DEVELOPMENT_PREPARATION","detector_evaluation":"NOT_EVALUATED",
            "geometry_reference":"BLOCKED","semantic_reference":"BLOCKED","rights":"PENDING",
            "independent_review":"PENDING","final_holdout":"NOT_EVALUATED","default_changed":False,
            "limitations":["No reference scoring or detector tuning.","Existing D3/D4 candidate generators, not a complete classifier.",
                           "Single-page PDFs lose document-level context; not equivalent to full-paper execution.",
                           "Reference review and document rights pending."]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    r=run(a.archive,a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(r,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!="pages"},sort_keys=True))


if __name__=="__main__":
    main()
