"""G05-G12 native/integration validation in one corpus pass. No new engine."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from math import isfinite
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import pymupdf
from core.ingestion_service import IngestionService
from reader.character_observation import canonical,encode
from reader.pdf_reader import PDFReader
from reader.geometry import rotate_bbox,intersection,checked_bbox
from document.native_geometry import bounding_union
from storage.document_repository import SQLiteRepository
from storage.source_storage import LocalSourceStore
from verification.test_general_completeness import GeneralCompletenessTests,authored_pdf
from .font_evidence import observe as font_observe
from .text_font_audit import run as font_oracle
from .page_extraction_audit import invalid_case,flat

ROOT=Path(__file__).resolve().parents[1]
MANIFEST=ROOT/"rev04e05z_g1/manifest.json"
STAGES=tuple("G%02d"%n for n in range(5,13))
TOL=1e-5


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(canonical(encode(value)).encode("utf-8"))


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def close(a,b):
    return len(a)==len(b) and all(isfinite(x) and isfinite(y) and abs(x-y)<=TOL for x,y in zip(a,b))


def unit_control(name):
    result=unittest.TestResult()
    GeneralCompletenessTests(name).run(result)
    return {"status":"PASS" if result.wasSuccessful() and result.testsRun==1 else "FAIL",
            "tests":result.testsRun,
            "failures":[str(e) for _,e in result.failures+result.errors]}


def rejection_controls():
    checks={}
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"fixture.pdf"
        for name,data,cap in (("malformed",b"%PDF-1.4\nnot a PDF",2000),
                              ("nonpdf",b"not a PDF",2000),("over_cap",flat(2)[0],1)):
            result=invalid_case(path,name,data,cap)
            checks[name]=result["status"]=="PASS"
        locked=Path(tmp)/"locked.pdf"
        with pymupdf.open() as doc:
            doc.new_page()
            doc.save(locked,encryption=pymupdf.PDF_ENCRYPT_AES_256,
                     owner_pw="fixture-owner",user_pw="fixture-user")
        checks["locked"]=invalid_case(path,"locked",locked.read_bytes())["status"]=="PASS"
        path.write_bytes(authored_pdf())
        for name,kw in (("dpi_low",{"page":1,"dpi":71}),("dpi_high",{"page":1,"dpi":301}),
                        ("page_zero",{"page":0}),("page_out_of_range",{"page":6}),
                        ("empty_bbox",{"page":1,"bbox":(10,10,10,20)})):
            try:
                PDFReader().render(path,**kw)
            except ValueError:
                checks[name]=True
            except Exception:
                checks[name]=False
            else:
                checks[name]=False
    return {"status":"PASS" if all(checks.values()) else "FAIL","checks":checks}


def extract_font_evidence(doc,xref):
    try:
        name,extension,subtype,data=doc.extract_font(xref)
        if not isinstance(data,bytes):
            return {"xref":xref,"status":"UNAVAILABLE","reason":"NONBYTE_PAYLOAD"}
        return {"xref":xref,"status":"OBSERVED" if data else "NO_PAYLOAD_RETURNED",
                "name":name,"extension":extension,"subtype":subtype,
                "byte_count":len(data),"sha256":sha(data)}
    except Exception as exc:
        return {"xref":xref,"status":"UNAVAILABLE","reason":type(exc).__name__}


def font_page(doc,index,cache):
    direct=doc.get_page_fonts(index,full=True)
    refs=[]
    for ordinal,row in enumerate(direct):
        xref=row[0]
        if type(xref) is int and 0<xref<doc.xref_length():
            if xref not in cache:
                cache[xref]=extract_font_evidence(doc,xref)
            refs.append(cache[xref])
        else:
            refs.append({"xref":xref,"status":"UNRESOLVED_RESOURCE"})
    try:
        observed=font_observe(doc,index)
        exact=(len(observed)==len(direct) and all(
            f.ordinal==i and f.xref==row[0] and f.engine_fields==tuple(row)
            for i,(f,row) in enumerate(zip(observed,direct,strict=True))))
        details=[asdict(f) for f in observed]
        cmaps=dict(Counter(f.to_unicode.status for f in observed))
        status="OBSERVED" if exact else "FIELD_MISMATCH"
    except Exception as exc:
        exact=False
        details=[]
        cmaps={}
        status="UNSUPPORTED:"+type(exc).__name__
    # Keep direct row identity and extract status even if an evidence adapter
    # rejects a resource. The complete PDF remains the authoritative payload.
    return {"native_rows":encode(direct),"references":refs,"adapter_status":status,
            "adapter_exact":exact,"cmap_statuses":cmaps,"adapter_sha256":digest(details),
            "font_rows":len(direct),"payload_statuses":dict(Counter(x["status"] for x in refs))}


def coordinate_page(page,stored):
    native={"rotation":page.rotation,"mediabox":tuple(page.mediabox),
            "cropbox":tuple(page.cropbox),"rendered_rect":tuple(page.rect)}
    rotation=page.rotation_matrix
    inverse=page.derotation_matrix
    transform=page.transformation_matrix
    matrices={"rotation":tuple(rotation),"derotation":tuple(inverse),
              "transformation":tuple(transform)}
    unrotated=page.rect*inverse
    # Check the native coordinate transforms in their declared frames only.
    # No assumptions that CropBox and MediaBox share a coordinate convention.
    corners=[unrotated.tl,unrotated.tr,unrotated.bl,unrotated.br]
    roundtrip=all(close(tuple(p),tuple((p*rotation)*inverse)) for p in corners)
    checks={"stored_native_fields":asdict(stored.geometry)==native,
            "finite_matrices":all(isfinite(x) for m in matrices.values() for x in m),
            "native_rotation_roundtrip":roundtrip,
            "native_visible_rect":close(tuple(unrotated*rotation),tuple(page.rect))}
    return {"fields":native,"matrices":matrices,"checks":checks,
            "unrotated_rect":tuple(unrotated)}


def geometry_page(page,stored,coord):
    bounds=coord["unrotated_rect"]
    width,height=bounds[2]-bounds[0],bounds[3]-bounds[1]
    boxes=[]
    excluded=Counter()
    for block in stored.blocks:
        try:
            box=checked_bbox(block.bbox)
        except (ValueError,TypeError):
            excluded["INVALID_OR_DEGENERATE"]+=1
            continue
        if not (0<=box[0]<box[2]<=width and 0<=box[1]<box[3]<=height):
            excluded["OUTSIDE_VISIBLE_FRAME"]+=1
            continue
        boxes.append(box)
    rotate_pass=sum(close(rotate_bbox(b,width,height,page.rotation),
                          tuple(pymupdf.Rect(b)*page.rotation_matrix)) for b in boxes)
    # Bounded adjacent pairs: compare existing helpers with native Rect APIs,
    # not a new geometry implementation. All eligible blocks retained.
    union_pass=intersection_pass=0
    for a,b in zip(boxes,boxes[1:]):
        ra,rb=pymupdf.Rect(a),pymupdf.Rect(b)
        union_pass+=int(close(bounding_union([a,b]),tuple(ra|rb)))
        expected=intersection(a,b)
        native=ra&rb
        intersection_pass+=int(native.is_empty if expected is None else close(expected,tuple(native)))
    pairs=max(0,len(boxes)-1)
    return {"eligible_blocks":len(boxes),"excluded":dict(excluded),"adjacent_pairs":pairs,
            "rotation_matches":rotate_pass,"union_matches":union_pass,"intersection_matches":intersection_pass,
            "checks":{"rotation":rotate_pass==len(boxes),"union":union_pass==pairs,
                      "intersection":intersection_pass==pairs}}


def document_state(repo,run):
    with repo.connect() as c:
        state=c.execute("SELECT status,document_json,error FROM runs WHERE id=?",(run,)).fetchone()
        return {"status":state[0],"document":json.loads(state[1]),"error":state[2]}


def db_integrity(repo):
    with repo.connect() as c:
        return {"integrity_check":c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],
                "foreign_key_check":c.execute("PRAGMA foreign_key_check").fetchall()==[]}


def evaluate(root):
    need(pymupdf.VersionBind=="1.26.7","ENGINE_DRIFT")
    controls={"G05":unit_control("test_G05_G08_coordinate_and_geometry"),
              "G06":font_oracle(),
              "G07":unit_control("test_G07_G09_G11_source_and_storage_roundtrip"),
              "G08":unit_control("test_G05_G08_coordinate_and_geometry"),
              "G09":unit_control("test_G07_G09_G11_source_and_storage_roundtrip"),
              "G10":unit_control("test_G10_G12_integrity_and_fail_closed"),
              "G11":unit_control("test_G07_G09_G11_source_and_storage_roundtrip"),
              "G12":rejection_controls()}
    controls["G12"]["existing_integrity_rejection"]=controls["G10"]["status"]
    if controls["G10"]["status"]!="PASS":
        controls["G12"]["status"]="FAIL"
    rows=[]
    papers={}
    for ident,name,version,role,n,size,want_sha in json.loads(MANIFEST.read_text(encoding="utf-8"))["papers"]:
        path=root/name
        data=path.read_bytes()
        need(role=="generalization_check" and len(data)==size and sha(data)==want_sha,"SOURCE_DRIFT:"+ident)
        with TemporaryDirectory() as tmp:
            work=Path(tmp)
            store=LocalSourceStore(work/"sources")
            repo=SQLiteRepository(work/"db.sqlite")
            service=IngestionService(store,repo,PDFReader())
            first=service.ingest(path)
            second=service.ingest(path)
            run=first["run_id"]
            replay_run=second["run_id"]
            before=repo.read_pages(run)
            replay=repo.read_pages(replay_run)
            source=repo.source_for_run(run,PDFReader.info)
            other_source=repo.source_for_run(replay_run,PDFReader.info)
            a=document_state(repo,run)
            b=document_state(repo,replay_run)
            need(len(before)==len(replay)==n,"PAGE_COUNT_DRIFT:"+ident)
            doc_checks={"G07":source==other_source and source.sha256==want_sha and source.size==size and run!=replay_run,
                        "G09":a==b and a["status"]=="SUCCEEDED" and a["document"]["page_count"]==n,
                        "G10":store.resolve(source).read_bytes()==data and all(db_integrity(repo).values()),
                        "G11":before==replay and {k:v for k,v in first.items() if k!="run_id"}==
                             {k:v for k,v in second.items() if k!="run_id"}}
            counts=Counter()
            statuses=Counter()
            payloads=Counter()
            cmaps=Counter()
            cache={}
            replay_cache={}
            with pymupdf.open(stream=data,filetype="pdf") as doc,pymupdf.open(stream=data,filetype="pdf") as again:
                need(len(doc)==len(again)==n,"NATIVE_PAGE_COUNT_DRIFT")
                doc_checks["G12"]=(a["document"]["warnings"]==(["PDF_REPAIRED"] if doc.is_repaired else []))
                for i,stored in enumerate(before):
                    p=doc[i]
                    q=again[i]
                    coord=coordinate_page(p,stored)
                    other_coord=coordinate_page(q,replay[i])
                    font=font_page(doc,i,cache)
                    other_font=font_page(again,i,replay_cache)
                    geom=geometry_page(p,stored,coord)
                    serialized=canonical(asdict(stored))
                    native=PDFReader._raw_page(p)
                    ordinals=[block.ordinal for block in stored.blocks]
                    checks={"G05":all(coord["checks"].values()),
                            "G06":font["adapter_exact"] and font==other_font,
                            "G07":doc_checks["G07"] and stored.number==i+1 and ordinals==list(range(len(ordinals))),
                            "G08":all(geom["checks"].values()),
                            "G09":doc_checks["G09"] and stored==native and canonical(json.loads(serialized))==serialized,
                            "G10":doc_checks["G10"],
                            "G11":doc_checks["G11"] and coord==other_coord and font==other_font,
                            "G12":doc_checks["G12"] and stored.warnings==(() if p.get_text("text",sort=False).strip() else ("NO_TEXT_LAYER",))}
                    metrics={"blocks":len(stored.blocks),"font_rows":font["font_rows"],
                             "eligible_geometry_blocks":geom["eligible_blocks"],"geometry_pairs":geom["adjacent_pairs"],
                             "excluded_geometry_blocks":sum(geom["excluded"].values()),
                             "font_unavailable_records":sum(v for k,v in font["payload_statuses"].items() if k in ("UNAVAILABLE","UNRESOLVED_RESOURCE"))}
                    stable={"page":stored.number,"block_refs":[[x.ordinal,x.kind] for x in stored.blocks],
                            "font_rows":font["native_rows"],"font_payloads":font["references"],
                            "font_cmaps":font["cmap_statuses"],"warnings":stored.warnings}
                    row={"paper":ident,"page":i+1,"source_sha256":want_sha,"checks":checks,
                         "counts":metrics,"coordinate_checks":coord["checks"],"geometry":geom,
                         "font_status":font["adapter_status"],"font_payload_statuses":font["payload_statuses"],
                         "font_cmap_statuses":font["cmap_statuses"],"stable_sha256":digest(stable),
                         "channel_sha256":{"coordinates":digest(coord),"font":digest(font),"stored_page":sha(serialized.encode("utf-8"))}}
                    rows.append(row)
                    counts.update(metrics)
                    statuses.update({k:int(v) for k,v in checks.items()})
                    payloads.update(font["payload_statuses"])
                    cmaps.update(font["cmap_statuses"])
                    print("INTEGRATED_PAGE "+json.dumps(row,sort_keys=True),flush=True)
            doc_checks["G10"]=doc_checks["G10"] and repo.read_pages(run)==before and repo.read_pages(replay_run)==replay and sha(path.read_bytes())==want_sha and store.resolve(source).read_bytes()==data
            papers[ident]={"pages":n,"pass_pages":dict(statuses),"counts":dict(counts),
                           "font_payload_statuses":dict(payloads),"font_cmap_statuses":dict(cmaps),
                           "document_checks":doc_checks,"unique_font_xrefs":len(cache)}
    need(len(rows)==69 and len(papers)==3,"DENOMINATOR_DRIFT")
    stages={}
    for k in STAGES:
        pages_pass=sum(r["checks"][k] for r in rows)
        documents_pass=sum(p["document_checks"].get(k,True) for p in papers.values())
        denominator_ok=(sum(r["counts"]["font_rows"] for r in rows)>0 if k=="G06" else
                        sum(r["counts"]["eligible_geometry_blocks"] for r in rows)>0 and
                        sum(r["counts"]["geometry_pairs"] for r in rows)>0 if k=="G08" else True)
        stages[k]={"status":"PASS" if pages_pass==69 and documents_pass==3 and
                   denominator_ok and controls[k]["status"]=="PASS" else "FAIL",
                   "pass_pages":pages_pass,"pages":69,"pass_documents":documents_pass,
                   "denominator_nonempty":denominator_ok,"authored_status":controls[k]["status"]}
    return {"revision":"REV-04G-G04-G12-NATIVE-INTEGRATED-01","platform":sys.platform,
            "engine_version":pymupdf.VersionBind,"engine_role":"INTERIM_ENGINE","target_engine":"RBE_OWNED",
            "transition_status":"REPLACEMENT_REQUIRED_DEFERRED","scope":"G05-G12_NATIVE_AND_EXISTING_INTEGRATION",
            "status":"PASS" if all(x["status"]=="PASS" for x in stages.values()) else "FAIL",
            "stages":stages,"authored":controls,"papers":papers,"rows":rows,
            "coordinate_tolerance_points":TOL,"full_source_fidelity":"NOT_EVALUATED",
            "font_semantic_mapping":"NOT_EVALUATED","product_vector_font_payload_persistence":"NOT_IMPLEMENTED",
            "arbitrary_exception_completeness":"NOT_EVALUATED","product_changed":False}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_root",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    report=evaluate(args.pdf_root)
    args.output.write_text(json.dumps(report,indent=2,sort_keys=True,ensure_ascii=True),encoding="utf-8")
    print("INTEGRATED_FINAL "+json.dumps({k:v for k,v in report.items() if k!="rows"},sort_keys=True),flush=True)
    raise SystemExit(0 if report["status"]=="PASS" else 1)
