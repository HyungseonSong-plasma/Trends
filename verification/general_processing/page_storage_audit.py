"""G01 storage format fixtures authored independently of the extraction engine."""
import argparse
import json
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from reader.pdf_reader import PDFReader
from .page_extraction_audit import pdf, valid_case, run as prior_audit


def compressed_stream(data, attrs):
    encoded=zlib.compress(data)
    return (b"<< "+attrs+b" /Filter /FlateDecode /Length "+
            str(len(encoded)).encode()+b" >>\nstream\n"+encoded+b"\nendstream")


def page(width, rotation=0):
    return f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} 200] /Rotate {rotation} >>".encode()


def objects():
    return {1:b"<< /Type /Catalog /Pages 2 0 R >>",
            2:b"<< /Type /Pages /Count 3 /Kids [5 0 R 3 0 R 4 0 R] >>",
            3:page(103),4:page(104,90),5:page(105,180)}


EXPECTED=[(1,"",105,200,180),(2,"",103,200,0),(3,"",104,200,90)]


def stream_pdf(use_objstm):
    obj=objects()
    out=bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    offsets={}
    compressed={}
    def write(i,data):
        offsets[i]=len(out)
        out.extend(f"{i} 0 obj\n".encode()+data+b"\nendobj\n")
    if use_objstm:
        ids=(2,3,4,5)
        body=bytearray()
        header=[]
        for pos,i in enumerate(ids):
            header.append(f"{i} {len(body)}")
            body.extend(obj.pop(i)+b"\n")
            compressed[i]=(6,pos)
        head=(" ".join(header)+"\n").encode()
        obj[6]=compressed_stream(head+body,
            f"/Type /ObjStm /N {len(ids)} /First {len(head)}".encode())
    for i,data in sorted(obj.items()):
        write(i,data)
    xref_id=7 if use_objstm else 6
    xref_offset=len(out)
    offsets[xref_id]=xref_offset
    records=bytearray()
    for i in range(xref_id+1):
        if i==0:
            typ,first,second=0,0,65535
        elif i in compressed:
            typ=2
            first,second=compressed[i]
        else:
            typ,first,second=1,offsets[i],0
        records.extend(bytes((typ,))+first.to_bytes(4,"big")+second.to_bytes(2,"big"))
    write(xref_id,compressed_stream(bytes(records),
          f"/Type /XRef /Size {xref_id+1} /Root 1 0 R /W [1 4 2] /Index [0 {xref_id+1}]".encode()))
    out.extend(f"startxref\n{xref_offset}\n%%EOF\n".encode())
    return bytes(out),EXPECTED


def incremental():
    obj=objects()
    base=pdf([obj[i] for i in range(1,6)])
    prev=int(base.rsplit(b"startxref\n",1)[1].splitlines()[0])
    if base[prev:prev+4]!=b"xref":
        raise ValueError("Invalid authored base xref")
    out=bytearray(base)
    offsets={}
    # Reorder 4 and 5; omit 3 from the page tree; replace 5; add 6.
    for i,data in ((2,b"<< /Type /Pages /Count 3 /Kids [4 0 R 6 0 R 5 0 R] >>"),
                   (5,page(155,270)),(6,page(106))):
        offsets[i]=len(out)
        out.extend(f"{i} 0 obj\n".encode()+data+b"\nendobj\n")
    xref=len(out)
    out.extend(b"xref\n2 1\n")
    out.extend(f"{offsets[2]:010d} 00000 n \n5 2\n".encode())
    for i in (5,6):
        out.extend(f"{offsets[i]:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size 7 /Root 1 0 R /Prev {prev} >>\nstartxref\n{xref}\n%%EOF\n".encode())
    updated=bytes(out)
    if updated[:len(base)]!=base:
        raise ValueError("Incremental prefix changed")
    return (base,EXPECTED),(updated,[(1,"",104,200,90),(2,"",106,200,0),(3,"",155,200,270)])


def run():
    prior=prior_audit()
    base,updated=incremental()
    fixtures=(("XREF_STREAM",stream_pdf(False)),("OBJECT_STREAM",stream_pdf(True)),
              ("INCREMENTAL_BASE",base),("INCREMENTAL_UPDATE",updated))
    rows=[]
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"storage.pdf"
        for name,(data,expected) in fixtures:
            row=valid_case(path,name,data,expected)
            warnings=PDFReader().inspect(path).warnings
            row["checks"]["unrepaired"]="PDF_REPAIRED" not in warnings
            row["status"]="PASS" if all(row["checks"].values()) else "FAIL"
            row["reader_warnings"]=list(warnings)
            rows.append(row)
    return {"revision":"REV-04G-G01-STORAGE","engine_version":pymupdf.VersionBind,
            "prior_scope_status":prior["status"],
            "prior_expected_pages":prior["expected_page_occurrences"],
            "prior_matched_pages":prior["ordered_page_matches"],
            "prior_rejection_checks":prior["rejection_checks"],
            "prior_passed_rejections":prior["passed_rejection_checks"],
            "additional_expected_pages":sum(r["metrics"]["pages_count"]["expected"] for r in rows),
            "additional_ordered_matches":sum(r["metrics"]["ordered_identity"]["observed"] for r in rows),
            "cases":rows,
            "status":"PASS" if prior["status"]=="PASS" and all(r["status"]=="PASS" for r in rows) else "FAIL",
            "universal_pdf_completeness":"NOT_EVALUATED","product_changed":False,
            "general_acceptance":"BLOCKED"}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    report=run()
    with args.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,indent=2,sort_keys=True)
    print(json.dumps(report,sort_keys=True))
    if report["status"]!="PASS":
        raise SystemExit("G01 storage format gate failed")


if __name__=="__main__":
    main()
