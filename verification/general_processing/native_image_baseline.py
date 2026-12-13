"""G03 native image audit, no alternate image parser or new product storage."""
import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from reader.pdf_reader import PDFReader
from reader.character_observation import canonical,encode
from core.ingestion_service import IngestionService
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from verification.test_general_completeness import authored_pdf,stream
from .page_extraction_audit import pdf

ROOT=Path(__file__).resolve().parents[1]
MANIFEST=ROOT/"rev04e05z_g1/manifest.json"
SAMPLES=bytes.fromhex("FF000000FF000000FFFFFFFF")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def evidence(value):
    # Retain all nonbinary fields, byte lengths and cryptographic digests.
    # This is an audit summary, not a recoverable image payload archive.
    if isinstance(value,bytes):
        return {"bytes":len(value),"sha256":sha(value)}
    if isinstance(value,dict):
        return {k:evidence(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):
        return [evidence(v) for v in value]
    return encode(value)


def digest(value):
    return sha(canonical(evidence(value)).encode("utf-8"))


def image_payload(doc,xref):
    result={"xref":xref}
    try:
        raw=doc.xref_stream_raw(xref)
        result["raw_stream"]=evidence(raw)
        image=doc.extract_image(xref)
        if not image or not isinstance(image.get("image"),bytes):
            result["status"]="UNAVAILABLE"
            return result
        result.update(status="OBSERVED",extraction=evidence(image))
        try:
            pix=pymupdf.Pixmap(doc,xref)
            result["pixels"]={"width":pix.width,"height":pix.height,"components":pix.n,
                              "alpha":pix.alpha,"stride":pix.stride,"samples":evidence(pix.samples)}
        except Exception as exc:
            result["pixels"]={"status":"UNAVAILABLE","error_type":type(exc).__name__}
    except Exception as exc:
        result.update(status="UNAVAILABLE",error_type=type(exc).__name__)
    return result


def observe(doc,page,cache):
    # A Page instance caches image-info after xrefs=True, including extra
    # digest/xref keys. Do not share the cache between observation channels.
    # Preserve the entire native result from each fresh Page, no field filtering.
    plain_page=doc[page.number]
    resolved_page=doc[page.number]
    native=plain_page.get_image_info()
    resolved=resolved_page.get_image_info(xrefs=True)
    resources=resolved_page.get_images(full=True)
    refs=sorted({x for r in resources for x in r[:2] if type(x) is int and x>0} |
                {r["xref"] for r in resolved if r["xref"]>0})
    for x in refs:
        if x not in cache:
            cache[x]=image_payload(doc,x)
    # Resource list and xref resolution are separate native observations.
    # xref=0 cannot establish inline identity on arbitrary real PDFs.
    return {"occurrences":evidence(native),"resolved_occurrences":evidence(resolved),
            "resources":evidence(resources),"payloads":[cache[x] for x in refs]}


def projection(info):
    return [{"bbox":list(r["bbox"]),"width":r["width"],"height":r["height"],
             "transform":list(r["transform"])} for r in info]


def compare_product(stored,obs):
    records=[b for b in stored.blocks if b.kind=="raster_image"]
    actual=[{"bbox":list(b.bbox),"width":b.attributes["width"],"height":b.attributes["height"],
             "transform":list(b.attributes["transform"])} for b in records]
    return actual==projection(obs["occurrences"])


def extended_fixture():
    # xref3 RGB 2x2 with soft mask xref4, xref5 unused RGB,
    # xref6 Form invoked twice, xref8 page stream with inline grayscale.
    return pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [7 0 R] >>",
        stream(SAMPLES,b"/Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB /BitsPerComponent 8 /SMask 4 0 R"),
        stream(bytes([255,128,64,0]),b"/Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceGray /BitsPerComponent 8"),
        stream(b"\x01\x02\x03",b"/Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceRGB /BitsPerComponent 8"),
        stream(b"q 20 0 0 30 0 0 cm /Im Do Q",b"/Type /XObject /Subtype /Form /BBox [0 0 20 30] /Resources << /XObject << /Im 3 0 R >> >>"),
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /XObject << /Fm 6 0 R /Unused 5 0 R >> >> /Contents 8 0 R >>",
        stream(b"q 1 0 0 1 10 20 cm /Fm Do Q\nq 1 0 0 1 50 20 cm /Fm Do Q\nq 10 0 0 10 100 20 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x7f\nEI Q")
    ])


def cache_diagnostic(doc):
    p=doc[0]
    cold=evidence(p.get_image_info())
    resolved=evidence(p.get_image_info(xrefs=True))
    warm=evidence(p.get_image_info())
    fresh=evidence(doc[0].get_image_info())
    additions=[sorted(set(b)-set(a)) for a,b in zip(cold,warm)]
    changed=[sorted(k for k in a if k not in b or a[k]!=b[k])
             for a,b in zip(cold,warm)]
    return {"cold":cold,"resolved":resolved,"warm":warm,"fresh":fresh,
            "added_fields":additions,"changed_or_missing_cold_fields":changed,
            "naive_replay":"PASS" if cold==warm else "FAIL",
            "checks":{"expected_three_records":len(cold)==len(warm)==len(resolved)==len(fresh)==3,
                      "known_cache_enrichment":additions==[["digest","xref"]]*3 and changed==[[]]*3,
                      "warm_equals_resolved":warm==resolved,
                      "fresh_equals_cold":fresh==cold,
                      "historical_naive_replay_failure_preserved":cold!=warm}}


def authored_controls():
    checks={}
    diagnostic=None
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"fixture.pdf"
        path.write_bytes(authored_pdf())
        with pymupdf.open(path) as doc:
            count=0
            for p,stored in zip(doc,PDFReader().pages(path),strict=True):
                obs=observe(doc,p,{})
                count+=len(obs["occurrences"])
                checks[f"legacy_page_{p.number+1}_product"]=compare_product(stored,obs)
                want=[] if p.number==4 else [[30,130,50,160],[90,150,100,160]]
                checks[f"legacy_page_{p.number+1}_geometry"]=sorted(r["bbox"] for r in obs["occurrences"])==want
                checks[f"legacy_page_{p.number+1}_resource"]=any(r[0]==4 for r in obs["resources"])
                checks[f"legacy_page_{p.number+1}_pixel_samples"]=pymupdf.Pixmap(doc,4).samples==SAMPLES
            checks["legacy_total_occurrences"]=count==8
        path.write_bytes(extended_fixture())
        with pymupdf.open(path) as doc:
            p=doc[0]
            obs=observe(doc,p,{})
            checks["extended_product"]=compare_product(next(PDFReader().pages(path)),obs)
            checks["nested_form_reuse_and_inline_geometry"]=sorted(r["bbox"] for r in obs["occurrences"])==[
                [10,150,30,180],[50,150,70,180],[100,170,110,180]]
            checks["nested_resource"]=any(r[0]==3 and r[1]==4 for r in obs["resources"])
            checks["unused_resource"]=any(r[0]==5 for r in obs["resources"])
            checks["base_samples"]=pymupdf.Pixmap(doc,3).samples==SAMPLES
            checks["soft_mask_samples"]=pymupdf.Pixmap(doc,4).samples==bytes([255,128,64,0])
            checks["unused_samples"]=pymupdf.Pixmap(doc,5).samples==b"\x01\x02\x03"
            checks["inline_and_repeated_xref"]=Counter(r["xref"] for r in obs["resolved_occurrences"])=={3:2,0:1}
            # Native dict image bytes may be reencoded. Decode using MuPDF
            # Pixmap, not a custom image decoder. Identify the authored inline
            # occurrence by its independently known bbox, not xref inference.
            blocks=[b for b in p.get_text("dict")["blocks"] if b["type"]==1 and
                    tuple(b["bbox"])==(100,170,110,180)]
            checks["inline_pixel_sample"]=len(blocks)==1 and pymupdf.Pixmap(blocks[0]["image"]).samples==b"\x7f"
            checks["extended_replay"]=obs==observe(doc,p,{})
            diagnostic=cache_diagnostic(doc)
            checks.update({"cache_"+k:v for k,v in diagnostic["checks"].items()})
            checks["extended_payloads"]=all(x["status"]=="OBSERVED" for x in obs["payloads"])
    return {"checks":checks,"status":"PASS" if all(checks.values()) else "FAIL",
            "cache_diagnostic":diagnostic,"known_occurrences":11,"native_api":"get_image_info/get_images/extract_image/Pixmap"}


def evaluate(root):
    need(pymupdf.VersionBind=="1.26.7","ENGINE_DRIFT")
    controls=authored_controls()
    rows=[]
    paper_counts={}
    for ident,name,version,role,n,size,want_sha in json.loads(MANIFEST.read_text(encoding="utf-8"))["papers"]:
        path=root/name
        data=path.read_bytes()
        need(role=="generalization_check" and len(data)==size and sha(data)==want_sha,"SOURCE_DRIFT:"+ident)
        totals=Counter()
        with TemporaryDirectory() as tmp:
            work=Path(tmp)
            store=LocalSourceStore(work/"sources")
            repo=SQLiteRepository(work/"db.sqlite")
            run=IngestionService(store,repo,PDFReader()).ingest(path)["run_id"]
            before=repo.read_pages(run)
            need(len(before)==n,"PAGE_COUNT_DRIFT:"+ident)
            cache={}
            second_cache={}
            with pymupdf.open(stream=data,filetype="pdf") as doc,pymupdf.open(stream=data,filetype="pdf") as second:
                need(len(doc)==len(second)==n,"NATIVE_PAGE_COUNT_DRIFT")
                for i,p in enumerate(doc):
                    obs=observe(doc,p,cache)
                    again=observe(second,second[i],second_cache)
                    checks={"product_projection_exact":compare_product(before[i],obs),
                            "native_repeat_exact":obs==again,
                            "page_identity":before[i].number==i+1}
                    counts={"occurrences":len(obs["occurrences"]),"resolved_records":len(obs["resolved_occurrences"]),
                            "xref_zero":sum(r["xref"]==0 for r in obs["resolved_occurrences"]),
                            "resource_rows":len(obs["resources"]),
                            "payload_references":len(obs["payloads"]),
                            "payload_unavailable":sum(r["status"]!="OBSERVED" for r in obs["payloads"]),
                            "pixels_unavailable":sum("samples" not in r.get("pixels",{}) for r in obs["payloads"])}
                    stable={"dimensions":[[r["width"],r["height"],r["xref"]] for r in obs["resolved_occurrences"]],
                            "resources":obs["resources"],"payloads":[{"xref":x["xref"],"status":x["status"],
                             "raw_stream":x.get("raw_stream"),"pixels":x.get("pixels")} for x in obs["payloads"]]}
                    row={"paper":ident,"page":i+1,"source_sha256":want_sha,"counts":counts,
                         "checks":checks,"status":"PASS" if all(checks.values()) else "FAIL",
                         "stable_sha256":digest(stable),"native_sha256":digest(obs),
                         "resource_evidence":obs["resources"],"payload_evidence":obs["payloads"]}
                    rows.append(row)
                    totals.update(counts)
                    totals["pages"]+=1
                    totals["pass_pages"]+=int(row["status"]=="PASS")
                    print("IMAGE_PAGE "+json.dumps(row,sort_keys=True),flush=True)
            need(repo.read_pages(run)==before and sha(path.read_bytes())==want_sha,"STORAGE_OR_SOURCE_MUTATED")
            totals["unique_payload_xrefs"]=len(cache)
            paper_counts[ident]=dict(totals)
    need(len(rows)==69,"DENOMINATOR_DRIFT")
    totals=Counter()
    for v in paper_counts.values():
        totals.update(v)
    passed=(controls["status"]=="PASS" and totals["pass_pages"]==69 and totals["occurrences"]>0)
    return {"revision":"REV-04G-G03-NATIVE-01-R1","platform":sys.platform,"engine_version":pymupdf.VersionBind,
            "engine_role":"INTERIM_ENGINE","target_engine":"RBE_OWNED","transition_status":"REPLACEMENT_REQUIRED_DEFERRED",
            "scope":"NATIVE_IMAGE_OCCURRENCE_PRESERVATION_AND_AUDIT_ONLY_RESOURCE_PAYLOAD",
            "status":"PASS" if passed else "FAIL","authored":controls,"papers":paper_counts,"totals":dict(totals),"rows":rows,
            "original_pdf_image_completeness":"NOT_EVALUATED","product_payload_persistence":"NOT_IMPLEMENTED",
            "mask_composition_and_clipping":"NOT_EVALUATED","product_changed":False}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_root",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    out=evaluate(args.pdf_root)
    args.output.write_text(json.dumps(out,indent=2,sort_keys=True,ensure_ascii=True),encoding="utf-8")
    print("IMAGE_FINAL "+json.dumps({k:v for k,v in out.items() if k!="rows"},sort_keys=True),flush=True)
    raise SystemExit(0 if out["status"]=="PASS" else 1)
