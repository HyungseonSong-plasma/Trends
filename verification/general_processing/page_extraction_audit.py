"""G01: independent authored page-tree enumeration oracle."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from reader.pdf_reader import PDFReader


def pdf(objects):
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


def stream(marker):
    data=f"BT /F1 10 Tf 20 70 Td ({marker}) Tj ET".encode()
    return b"<< /Length "+str(len(data)).encode()+b" >>\nstream\n"+data+b"\nendstream"


def flat(n):
    kids=" ".join(f"{i+3} 0 R" for i in range(n))
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",
             f"<< /Type /Pages /Count {n} /Kids [{kids}] >>".encode()]
    objects.extend(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {100+i} 100] >>".encode() for i in range(n))
    return pdf(objects),[(i+1,"",100+i,100,0) for i in range(n)]


def nested():
    # Root -> 4 -> 5 -> 6 -> 8/7. Root then 10 -> 11/9/12.
    # Xref order differs from Kids order. 8 and 11 reuse the same stream.
    objects=[
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 5 /Kids [4 0 R 10 0 R] /MediaBox [0 0 200 100] /Resources << /Font << /F1 3 0 R >> >> >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Pages /Parent 2 0 R /Count 2 /Kids [5 0 R] >>",
        b"<< /Type /Pages /Parent 4 0 R /Count 2 /Kids [6 0 R] >>",
        b"<< /Type /Pages /Parent 5 0 R /Count 2 /Kids [8 0 R 7 0 R] >>",
        b"<< /Type /Page /Parent 6 0 R >>",
        b"<< /Type /Page /Parent 6 0 R /Contents 13 0 R /Rotate 90 >>",
        b"<< /Type /Page /Parent 10 0 R >>",
        b"<< /Type /Pages /Parent 2 0 R /Count 3 /Kids [11 0 R 9 0 R 12 0 R] >>",
        b"<< /Type /Page /Parent 10 0 R /Contents 13 0 R /Rotate 180 >>",
        b"<< /Type /Page /Parent 10 0 R /Contents 14 0 R /Rotate 270 >>",
        stream("SHARED"),stream("LAST")
    ]
    return pdf(objects),[(1,"SHARED",200,100,90),(2,"",200,100,0),
                         (3,"SHARED",200,100,180),(4,"",200,100,0),
                         (5,"LAST",200,100,270)]


def witness(page):
    x0,y0,x1,y1=page.geometry.mediabox
    return (page.number,page.text.strip(),x1-x0,y1-y0,page.geometry.rotation)


def valid_case(path,name,data,expected,cap=2000):
    path.write_bytes(data)
    reader=PDFReader(max_pages=cap)
    first=tuple(reader.pages(path))
    detail=tuple(reader.pages_with_detail(path))
    repeated=tuple(reader.pages(path))
    actual=[witness(p) for p in first]
    other=[witness(p) for p,d in detail]
    n=len(expected)
    metrics={
        "inspect_count":{"expected":n,"observed":reader.inspect(path).page_count},
        "pages_count":{"expected":n,"observed":len(first)},
        "detail_pages_count":{"expected":n,"observed":len(detail)},
        "ordered_identity":{"expected":n,"observed":sum(a==b for a,b in zip(actual,expected))},
        "detail_ordered_identity":{"expected":n,"observed":sum(a==b for a,b in zip(other,expected))},
        "repeat_page_identity":{"expected":n,"observed":sum(a==b for a,b in zip(first,repeated))},
    }
    checks={k:v["expected"]==v["observed"] for k,v in metrics.items()}
    checks.update(unique_indices=len({p.number for p in first})==n,
                  exact_replay=first==repeated,
                  exact_detail_pages=first==tuple(p for p,d in detail),
                  source_unchanged=path.read_bytes()==data)
    return {"case":name,"fixture_sha256":hashlib.sha256(data).hexdigest(),
            "metrics":metrics,"checks":checks,"status":"PASS" if all(checks.values()) else "FAIL"}


def invalid_case(path,name,data,cap=2000):
    path.write_bytes(data)
    reader=PDFReader(max_pages=cap)
    checks={}
    errors={}
    for method in ("inspect","pages","pages_with_detail"):
        try:
            result=getattr(reader,method)(path)
            if method!="inspect":
                next(result)
        except Exception as exc:
            # StopIteration alone would be a silently empty iterator, not rejection.
            checks[method]=not isinstance(exc,StopIteration)
            errors[method]=type(exc).__name__
        else:
            checks[method]=False
    return {"case":name,"checks":checks,"errors":errors,
            "status":"PASS" if all(checks.values()) else "FAIL"}


def run():
    with TemporaryDirectory() as tmp:
        p=Path(tmp)/"fixture.pdf"
        valid=[valid_case(p,"SINGLE",*flat(1)),
               valid_case(p,"NESTED_SHARED_BLANK",*nested()),
               valid_case(p,"DEFAULT_CAP_2000",*flat(2000)),
               valid_case(p,"CUSTOM_CAP_3",*flat(3),cap=3)]
        invalid=[invalid_case(p,"OVER_DEFAULT_CAP",flat(2001)[0]),
                 invalid_case(p,"OVER_CUSTOM_CAP",flat(4)[0],cap=3),
                 invalid_case(p,"ZERO_PAGES",flat(0)[0]),
                 invalid_case(p,"MALFORMED",b"%PDF-1.4\nnot a PDF"),
                 invalid_case(p,"NON_PDF",b"not a PDF")]
        encrypted=Path(tmp)/"locked.pdf"
        with pymupdf.open() as doc:
            doc.new_page()
            doc.save(encrypted,encryption=pymupdf.PDF_ENCRYPT_AES_256,
                     owner_pw="fixture-owner",user_pw="fixture-user")
        invalid.append(invalid_case(p,"LOCKED",encrypted.read_bytes()))
    total=sum(row["metrics"]["pages_count"]["expected"] for row in valid)
    return {"revision":"REV-04G-G01","scope":"AUTHORED_PAGE_TREE_FIXTURES",
            "engine_version":pymupdf.VersionBind,"valid_cases":valid,"invalid_cases":invalid,
            "expected_page_occurrences":total,
            "ordered_page_matches":sum(row["metrics"]["ordered_identity"]["observed"] for row in valid),
            "rejection_checks":sum(len(row["checks"]) for row in invalid),
            "passed_rejection_checks":sum(sum(row["checks"].values()) for row in invalid),
            "status":"PASS" if all(row["status"]=="PASS" for row in valid+invalid) else "FAIL",
            "universal_pdf_completeness":"NOT_EVALUATED","general_acceptance":"BLOCKED",
            "product_changed":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    report=run()
    with args.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,indent=2,sort_keys=True)
    print(json.dumps(report,sort_keys=True))
    if report["status"]!="PASS":
        raise SystemExit("G01 scoped page enumeration failed")


if __name__=="__main__":
    main()
