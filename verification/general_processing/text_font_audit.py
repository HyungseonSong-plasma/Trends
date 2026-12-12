"""Independent authored byte-stream oracle for simple font Unicode fidelity."""
import argparse
import base64
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from document.evidence import canonical
from reader.pdf_reader import PDFReader
from verification.native_primitives.inventory import build, verify
from verification.general_processing.font_evidence import snapshot

CMAP=b"""/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /FixtureUnicode def
/CMapType 2 def
1 begincodespacerange
<00> <FF>
endcodespacerange
4 beginbfchar
<41> <03B1>
<42> <00660069>
<43> <D835DEFC>
<44> <00650301>
endbfchar
endcmap
CMapName currentdict /CMap defineresource pop
end
end
"""
CASES=(("WINANSI","4180E9","A\u20ac\u00e9",3),
       ("TOUNICODE","41424344","\u03b1fi\U0001d6fce\u0301",4))


def stream(data):
    return b"<< /Length "+str(len(data)).encode()+b" >>\nstream\n"+data+b"\nendstream"


def authored_pdf():
    objects=[
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 2 /Kids [6 0 R 7 0 R] >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding /ToUnicode 5 0 R >>",
        stream(CMAP),
    ]
    for i,(_,encoded,_,font) in enumerate(CASES):
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 "+
                       str(font).encode()+b" 0 R >> >> /Contents "+str(8+i).encode()+b" 0 R >>")
    for _,encoded,_,_ in CASES:
        objects.append(stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm <"+encoded.encode()+b"> Tj ET"))
    out=bytearray(b"%PDF-1.4\n")
    offsets=[0]
    for i,obj in enumerate(objects,1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode()+obj+b"\nendobj\n")
    xref=len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(out)


def cp(text):
    return [f"{ord(c):04X}" for c in text]


def run():
    data=authored_pdf()
    sha=hashlib.sha256(data).hexdigest()
    rows=[]
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"authored-font.pdf"
        path.write_bytes(data)
        pages=tuple(PDFReader().pages_with_detail(path))
        if len(pages)!=len(CASES):
            raise ValueError("Fixture page count mismatch")
        for i,((name,encoded,want,font_xref),(page,detail)) in enumerate(zip(CASES,pages,strict=True)):
            inv=build(detail,[],300,300)
            actual="".join(g.char or "" for g in inv.glyphs)
            snap=snapshot(path,i)
            fonts=snap["fonts"]
            resource=fonts[0] if len(fonts)==1 else {}
            cmap=resource.get("to_unicode",{})
            checks={
                "page_identity":page.number==i+1,
                "source_identity":snap["source_sha256"]==sha,
                "native_snapshot_fidelity":verify(inv,detail,[],300,300),
                "exact_unicode":actual==want and all(isinstance(g.char,str) and g.char for g in inv.glyphs),
                "font_span_fields":bool(inv.spans) and all(s.font=="Helvetica" and s.size==12 for s in inv.spans),
                "resource_identity":resource.get("xref")==font_xref,
                "encoding":tuple(resource.get("encoding",()))==("name","/WinAnsiEncoding"),
                "descriptor_absent":tuple(resource.get("descriptor",()))==("null","null"),
                "cmap_evidence":(
                    cmap.get("status")=="ABSENT_OR_NULL" and cmap.get("xref") is None
                    if name=="WINANSI" else
                    cmap.get("status")=="OBSERVED" and cmap.get("xref")==5 and
                    cmap.get("raw_b64")==base64.b64encode(CMAP).decode("ascii") and
                    cmap.get("decoded_b64")==base64.b64encode(CMAP).decode("ascii")
                ),
                "deterministic_font_snapshot":snap==snapshot(path,i),
                "canonical_serialization":canonical(json.loads(canonical(snap)))==canonical(snap),
            }
            rows.append({"case":name,"source_code_hex":encoded,"expected_codepoints":cp(want),
                         "observed_codepoints":cp(actual),"native_character_records":len(inv.glyphs),
                         "span_count":len(inv.spans),"font_resource_count":len(fonts),
                         "cmap_status":cmap.get("status"),"checks":checks,
                         "status":"PASS" if all(checks.values()) else "FAIL"})
    return {"revision":"REV-04G-02","scope":"AUTHORED_SIMPLE_TYPE1_ONLY",
            "fixture_sha256":sha,"cmap_sha256":hashlib.sha256(CMAP).hexdigest(),
            "engine_version":pymupdf.VersionBind,"cases":rows,
            "status":"PASS" if all(row["status"]=="PASS" for row in rows) else "FAIL",
            "general_acceptance":"BLOCKED","runtime_changed":False,
            "arbitrary_fonts":"NOT_EVALUATED","physical_glyph_identity":"NOT_EVALUATED"}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    report=run()
    with args.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,indent=2,sort_keys=True,allow_nan=False)
    print(json.dumps(report,sort_keys=True))
    if report["status"]!="PASS":
        raise SystemExit("Scoped authored font fidelity gate failed")


if __name__=="__main__":
    main()
