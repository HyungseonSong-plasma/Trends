"""G04 native vector observation audit. Not an original PDF path parser."""
import argparse
from collections import Counter
import hashlib
import json
from math import isfinite
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pymupdf
from reader.character_observation import canonical,encode
from reader.pdf_reader import PDFReader
from core.ingestion_service import IngestionService
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from verification.native_primitives.inventory import vectors_from_drawings
from verification.test_general_completeness import stream
from .page_extraction_audit import pdf

ROOT=Path(__file__).resolve().parents[1]
MANIFEST=ROOT/"rev04e05z_g1/manifest.json"
PRIOR=ROOT/"rev04e05z_r1b/result.json"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(canonical(encode(value)).encode("utf-8"))


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def observe(doc,index):
    # Separate Page handles to avoid interactions between native channels.
    return {"drawings":doc[index].get_drawings(),
            "extended":doc[index].get_drawings(extended=True),
            "compact":doc[index].get_cdrawings()}


def stable(rows):
    return [[r.get("type"),r.get("seqno"),r.get("level"),
             [i[0] for i in r.get("items",[])]] for r in rows]


def compare_inventory(drawings):
    paths=vectors_from_drawings(drawings)
    if len(paths)!=len(drawings):
        return False
    for i,(path,d) in enumerate(zip(paths,drawings,strict=True)):
        rect=d.get("rect")
        expected=tuple(rect) if rect is not None and all(isfinite(x) for x in rect) else None
        if (path.index!=i or path.seqno!=d.get("seqno") or path.bbox!=expected or
            path.kinds!=tuple(x[0] for x in d["items"]) or
            path.source!=canonical(encode(d)) or
            canonical(json.loads(path.source))!=path.source):
            return False
    return True


def fixture():
    # Coordinates and expected native observations are authored independently.
    return pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 2 /Kids [3 0 R 4 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /XObject << /Fm 6 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
        stream(b"2 w 1 0 0 RG [3 2] 1 d 10 20 m 30 20 l S\n"
               b"0 0 1 rg 40 20 m 45 30 55 40 60 20 c f\n"
               b"0 1 0 rg 0 G 1 w 70 20 20 10 re B\n"
               b"q 10 60 30 30 re W n 0 G 0 70 m 50 70 l S Q\n"
               b"q 1 0 0 1 100 100 cm /Fm Do Q\n"
               b"q 1 0 0 1 140 100 cm /Fm Do Q"),
        stream(b"0 G 1 w 0 0 m 10 10 l S",
               b"/Type /XObject /Subtype /Form /BBox [0 0 20 20] /Resources << >>")
    ])


def authored_controls():
    data=fixture()
    with pymupdf.open(stream=data,filetype="pdf") as doc:
        obs=observe(doc,0)
        d=obs["drawings"]
        e=obs["extended"]
        c=obs["compact"]
        checks={"six_painted_paths":len(d)==6,
                "paint_types":[x["type"] for x in d]==["s","f","fs","s","s","s"],
                "item_types":[[i[0] for i in x["items"]] for x in d]==[["l"],["c"],["re"],["l"],["l"],["l"]],
                "inventory_exact":compare_inventory(d),
                "replay_exact":encode(obs)==encode(observe(doc,0)),
                "empty_page":all(not v for v in observe(doc,1).values()),
                "compact_path_types":[x["type"] for x in c]==["s","f","fs","s","s","s"],
                "extended_paint_and_clip_types":[x["type"] for x in e]==["s","f","fs","clip","s","clip","s","clip","s"],
                "extended_clip_rects":[tuple(x["scissor"]) for x in e if x["type"]=="clip"]==
                    [(10,110,40,140),(100,80,120,100),(140,80,160,100)]}
        if len(d)==6:
            checks.update(
                line_points=[tuple(x) for x in d[0]["items"][0][1:]]==[(10,180),(30,180)],
                line_style=d[0]["width"]==2 and d[0]["color"]==(1.,0.,0.) and d[0]["dashes"]=="[ 3 2 ] 1",
                curve_controls=[tuple(x) for x in d[1]["items"][0][1:]]==[(40,180),(45,170),(55,160),(60,180)],
                fill_color=d[1]["fill"]==(0.,0.,1.),
                rectangle=tuple(d[2]["rect"])==(70,170,90,180) and d[2]["fill"]==(0.,1.,0.) and d[2]["width"]==1,
                unclipped_line_observation=tuple(d[3]["rect"])==(0,130,50,130),
                repeated_form_geometry=[tuple(x["rect"]) for x in d[4:]]==[(100,90,110,100),(140,90,150,100)])
        else:
            checks["geometry_checks_available"]=False
        return {"status":"PASS" if all(checks.values()) else "FAIL","checks":checks,
                "source_sha256":sha(data),"channels":encode(obs),"painted_paths":len(d),
                "clip_records":sum(x["type"]=="clip" for x in e)}


def evaluate(root):
    need(pymupdf.VersionBind=="1.26.7","ENGINE_DRIFT")
    authored=authored_controls()
    prior=json.loads(PRIOR.read_text(encoding="utf-8"))
    rows=[]
    papers={}
    for ident,name,version,role,n,size,want_sha in json.loads(MANIFEST.read_text(encoding="utf-8"))["papers"]:
        path=root/name
        data=path.read_bytes()
        need(role=="generalization_check" and len(data)==size and sha(data)==want_sha,"SOURCE_DRIFT:"+ident)
        counts=Counter()
        items=Counter()
        ext_types=Counter()
        with TemporaryDirectory() as tmp:
            work=Path(tmp)
            store=LocalSourceStore(work/"sources")
            repo=SQLiteRepository(work/"db.sqlite")
            run=IngestionService(store,repo,PDFReader()).ingest(path)["run_id"]
            before=repo.read_pages(run)
            need(len(before)==n,"STORED_PAGE_COUNT_DRIFT")
            with pymupdf.open(stream=data,filetype="pdf") as doc,pymupdf.open(stream=data,filetype="pdf") as again:
                need(len(doc)==len(again)==n,"NATIVE_PAGE_COUNT_DRIFT")
                for i in range(n):
                    obs=observe(doc,i)
                    d=obs["drawings"]
                    ec=Counter(x["type"] for x in obs["extended"])
                    kinds=Counter(v[0] for x in d for v in x["items"])
                    checks={"inventory_exact":compare_inventory(d),
                            "native_repeat_exact":encode(obs)==encode(observe(again,i)),
                            "page_identity":before[i].number==i+1}
                    metrics={"paths":len(d),"items":sum(kinds.values()),
                             "compact_paths":len(obs["compact"]),"extended_records":len(obs["extended"]),
                             "degenerate_paths":sum(x.get("rect") is not None and
                                 (x["rect"].x0==x["rect"].x1 or x["rect"].y0==x["rect"].y1) for x in d)}
                    row={"paper":ident,"page":i+1,"source_sha256":want_sha,
                         "counts":metrics,"item_types":dict(kinds),"extended_types":dict(ec),
                         "checks":checks,"status":"PASS" if all(checks.values()) else "FAIL",
                         "stable_sha256":digest({k:stable(v) for k,v in obs.items()}),
                         "channel_sha256":{k:digest(v) for k,v in obs.items()}}
                    rows.append(row)
                    counts.update(metrics)
                    items.update(kinds)
                    ext_types.update(ec)
                    counts["pages"]+=1
                    counts["pass_pages"]+=int(row["status"]=="PASS")
                    print("VECTOR_PAGE "+json.dumps(row,sort_keys=True),flush=True)
            need(repo.read_pages(run)==before and sha(path.read_bytes())==want_sha,"SOURCE_OR_STORAGE_MUTATED")
        old=prior["paper_counts"][ident]
        match=(counts["paths"]==old["vector_paths"] and dict(items)==old["vector_items"] and
               counts["degenerate_paths"]==old["degenerate_vector_paths"])
        counts["historical_match"]=int(match)
        papers[ident]={**counts,"item_types":dict(items),"extended_types":dict(ext_types),
                       "prior_paths":old["vector_paths"]}
    need(len(rows)==69 and len(papers)==3,"DENOMINATOR_DRIFT")
    totals=Counter()
    for p in papers.values():
        totals.update({k:v for k,v in p.items() if type(v) is int})
    passed=(authored["status"]=="PASS" and totals["pass_pages"]==69 and totals["historical_match"]==3 and totals["paths"]>0)
    return {"revision":"REV-04G-G04-NATIVE-01","platform":sys.platform,
            "engine_version":pymupdf.VersionBind,"engine_role":"INTERIM_ENGINE","target_engine":"RBE_OWNED",
            "transition_status":"REPLACEMENT_REQUIRED_DEFERRED",
            "scope":"NATIVE_VECTOR_INVENTORY_AND_EXTENDED_AUDIT_ONLY",
            "status":"PASS" if passed else "FAIL","authored":authored,"papers":papers,
            "totals":dict(totals),"rows":rows,"original_path_operator_identity":"NOT_EVALUATED",
            "visual_clipping_completeness":"NOT_EVALUATED","product_vector_persistence":"NOT_IMPLEMENTED",
            "product_changed":False}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_root",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    out=evaluate(args.pdf_root)
    args.output.write_text(json.dumps(out,indent=2,sort_keys=True),encoding="utf-8")
    print("VECTOR_FINAL "+json.dumps({k:v for k,v in out.items() if k!="rows"},sort_keys=True),flush=True)
    raise SystemExit(0 if out["status"]=="PASS" else 1)
