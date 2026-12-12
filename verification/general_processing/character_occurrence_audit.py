"""G02: authored source occurrences vs independent native observation channels."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from reader.pdf_reader import PDFReader
from verification.native_primitives.inventory import build, verify, hash_native
from .page_extraction_audit import pdf
from .text_font_audit import run as prior_audit, stream

# Oracle is written before extraction; PDF codes here are known authored bytes,
# not claimed to have been recovered from rawdict or glyph IDs.
CASES=(
    ("TEXT_SHOW_OPERATORS",b"BT /F1 12 Tf 20 TL 1 0 0 1 30 240 Tm (AB) Tj T* [(C) 0 (D)] TJ (EF) ' 0 0 (GH) \" ET","ABCDEFGH","ABCDEFGH",False,False),
    ("REPEATED_OVERPRINT",b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (X) Tj ET BT /F1 12 Tf 1 0 0 1 30 240 Tm (X) Tj ET","XX","XX",False,False),
    ("EXPLICIT_SPACE",b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (A B) Tj ET BT /F1 12 Tf 1 0 0 1 90 240 Tm (C) Tj ET","A BC","A BC",False,False),
    ("ROTATED_TEXT",b"BT /F1 12 Tf 0 1 -1 0 40 100 Tm (UP) Tj ET","UP","UP",False,False),
    ("INVISIBLE_TEXT",b"BT /F1 12 Tf 3 Tr 1 0 0 1 30 240 Tm (HIDE) Tj ET","HIDE","HIDE",False,False),
    ("OUTSIDE_CROP",b"BT /F1 12 Tf 1 0 0 1 50 240 Tm (V) Tj ET BT /F1 12 Tf 1 0 0 1 5 240 Tm (O) Tj ET","V","VO",True,False),
    ("UNKNOWN_GLYPH_NAME",b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (A) Tj ET",None,None,False,True),
)


def fixture(content,crop,unknown):
    encoding=(b"<< /Type /Encoding /BaseEncoding /WinAnsiEncoding /Differences [65 /NotARealGlyphName] >>"
              if unknown else b"/WinAnsiEncoding")
    return pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [4 0 R] >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding "+encoding+b" >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "+
        (b"/CropBox [20 20 280 280] " if crop else b"")+
        b"/Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
        stream(content),
    ])


def codepoints(detail,exclude_synthetic=False):
    return [ord(c) for b in detail["blocks"] for l in b.get("lines",())
            for s in l["spans"] for g in s["chars"]
            if not (exclude_synthetic and g.get("synthetic") is True) for c in g["c"]]


def observe(page):
    # Disable unknown-value fallback only in an additional diagnostic channel.
    flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    flags &= ~(pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE |
               pymupdf.TEXT_USE_GID_FOR_UNKNOWN_UNICODE)
    return page.get_text("rawdict",flags=flags,sort=False),page.get_texttrace()


def run():
    prior=prior_audit()
    rows=[]
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"authored-character.pdf"
        for name,content,want_raw,want_trace,crop,unknown in CASES:
            data=fixture(content,crop,unknown)
            path.write_bytes(data)
            p,detail=next(PDFReader().pages_with_detail(path))
            w=h=260 if crop else 300
            inv=build(detail,[],w,h)
            with pymupdf.open(path) as doc:
                strict,trace=observe(doc[0])
                strict2,trace2=observe(doc[0])
            raw=codepoints(detail,True)
            strict_cp=codepoints(strict,True)
            trace_cp=[c[0] for s in trace for c in s["chars"]]
            known=not unknown
            expected_raw=list(map(ord,want_raw)) if known else None
            expected_trace=list(map(ord,want_trace)) if known else None
            checks={
                "source_unchanged":path.read_bytes()==data,
                "inventory_fidelity":verify(inv,detail,[],w,h),
                "rawdict_replay":next(PDFReader().pages_with_detail(path))[1]==detail,
                "diagnostic_replay":hash_native(strict)==hash_native(strict2) and hash_native(trace)==hash_native(trace2),
                "invisible_trace_type":any(s["type"]==3 for s in trace) if name=="INVISIBLE_TEXT" else True,
            }
            # Do not turn a failed channel into success by taking a union.
            raw_match=Counter(raw)==Counter(expected_raw) if known else None
            trace_match=Counter(trace_cp)==Counter(expected_trace) if known else None
            strict_match=Counter(strict_cp)==Counter(expected_raw) if known else None
            rows.append({"case":name,"source_sha256":hashlib.sha256(data).hexdigest(),
                         "source_content_sha256":hashlib.sha256(content).hexdigest(),
                         "expected_raw_codepoints":expected_raw,"expected_trace_codepoints":expected_trace,
                         "raw_codepoints":raw,"strict_codepoints":strict_cp,"trace_codepoints":trace_cp,
                         "native_records":len(inv.glyphs),
                         "synthetic_records":sum(g.synthetic is True for g in inv.glyphs),
                         "trace_records":sum(len(s["chars"]) for s in trace),
                         "trace_types":[s["type"] for s in trace],
                         "raw_occurrence_accuracy":"PASS" if raw_match else "FAIL" if known else "NOT_EVALUATED",
                         "strict_occurrence_accuracy":"PASS" if strict_match else "FAIL" if known else "NOT_EVALUATED",
                         "trace_occurrence_accuracy":"PASS" if trace_match else "FAIL" if known else "NOT_EVALUATED",
                         "checks":checks,
                         "status":"FAIL" if not all(checks.values()) or (known and not (raw_match and strict_match and trace_match)) else "PASS" if known else "UNKNOWN"})
    known_rows=[r for r in rows if r["expected_raw_codepoints"] is not None]
    return {"revision":"REV-04G-G02-01","engine_version":pymupdf.VersionBind,
            "prior_unicode_scope_status":prior["status"],"cases":rows,
            "known_cases":len(known_rows),
            "rawdict_pass_cases":sum(r["raw_occurrence_accuracy"]=="PASS" for r in known_rows),
            "trace_pass_cases":sum(r["trace_occurrence_accuracy"]=="PASS" for r in known_rows),
            "status":"PASS" if prior["status"]=="PASS" and all(r["status"]=="PASS" for r in known_rows) and all(all(r["checks"].values()) for r in rows) else "FAIL",
            "unknown_mapping_accuracy":"NOT_EVALUATED","general_source_code_recovery":"NOT_EVALUATED",
            "general_acceptance":"BLOCKED","product_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    report=run()
    with args.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,indent=2,sort_keys=True,allow_nan=False)
    print(json.dumps(report,sort_keys=True))
    if report["status"]!="PASS":
        raise SystemExit("G02 scoped occurrence fidelity failed")


if __name__=="__main__":
    main()
