"""Qualification of a typed qpdf syntax adapter, not a product extractor.

No replacement or fallback in production. No Unicode/glyph/lexical identity claim.
"""
import argparse
from collections import Counter
from io import BytesIO
import hashlib
import json
from pathlib import Path
import warnings

import pikepdf
from reader.native_worker_limits import install_limits
from .page_extraction_audit import pdf as authored_pdf
from .text_font_audit import stream

MAX_OPERATIONS=300_000
MAX_VISITS=1024
MAX_DEPTH=16
ROOT=Path(__file__).resolve().parents[1]
VERSION="10.18.4"


def need(ok,message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def parse(obj):
    instructions=pikepdf.parse_content_stream(obj)
    need(len(instructions)<=MAX_OPERATIONS,"OPERATION_LIMIT")
    return instructions


def shows(instructions):
    rows=[]
    for oi,inst in enumerate(instructions):
        if isinstance(inst,pikepdf.ContentStreamInlineImage):
            continue
        op=str(inst.operator)
        args=inst.operands
        if op=="TJ":
            need(len(args)==1 and isinstance(args[0],pikepdf.Array),"TJ_TYPE")
            parts=[(i,bytes(v)) for i,v in enumerate(args[0]) if isinstance(v,pikepdf.String)]
        elif op in ("Tj","'",'"'):
            index=2 if op=='"' else 0
            need(len(args)==index+1 and isinstance(args[index],pikepdf.String),"SHOW_TYPE")
            parts=[(index,bytes(args[index]))]
        else:
            continue
        rows.extend((oi,op,i,raw.hex().upper()) for i,raw in parts)
    return rows


def inherited_resources(page):
    obj=page.obj
    visited=set()
    while obj is not None:
        key=tuple(obj.objgen)
        need(key not in visited and len(visited)<128,"PAGE_RESOURCE_CYCLE")
        visited.add(key)
        res=obj.get("/Resources")
        if res is not None:
            return res
        obj=obj.get("/Parent")
    return pikepdf.Dictionary()


def page_probe(page):
    resources=inherited_resources(page)
    content=page.obj.get("/Contents")
    roots=list(content) if isinstance(content,pikepdf.Array) else ([] if content is None else [content])
    counts=Counter()
    visits=[]
    code_rows=[]
    root_shows=[]
    root_ops=[]
    total_ops=0
    def walk(st,res,path,slot,ancestors):
        nonlocal total_ops
        key=tuple(st.objgen)
        need(isinstance(st,pikepdf.Stream) and key!=(0,0),"STREAM_REFERENCE")
        need(key not in ancestors and len(path)<=MAX_DEPTH and len(visits)<MAX_VISITS,"VISIT_LIMIT")
        instructions=parse(st)
        total_ops+=len(instructions)
        need(total_ops<=MAX_OPERATIONS,"TOTAL_OPERATION_LIMIT")
        # Source stream hash + typed instruction ordinal; not original lexical offset.
        visits.append({"stream":key,"slot":slot,"path":path,"sha256":sha(st.read_bytes())})
        local=shows(instructions)
        if not path:
            root_shows.extend((op,i,h) for _,op,i,h in local)
        by_op={}
        for record in local:
            by_op.setdefault(record[0],[]).append(record)
        for oi,inst in enumerate(instructions):
            if isinstance(inst,pikepdf.ContentStreamInlineImage):
                counts["INLINE_IMAGE"]+=1
                if not path:
                    root_ops.append("INLINE_IMAGE")
                continue
            op=str(inst.operator)
            counts[op]+=1
            if not path:
                root_ops.append(op)
            for record in by_op.get(oi,[]):
                code_rows.append([slot,path,list(key),*record])
            if op=="Do":
                need(len(inst.operands)==1 and isinstance(inst.operands[0],pikepdf.Name),"DO_TYPE")
                name=str(inst.operands[0])
                xobjects=res.get("/XObject",pikepdf.Dictionary())
                target=xobjects.get(name)
                need(isinstance(target,pikepdf.Stream),"XOBJECT_REFERENCE")
                if str(target.get("/Subtype"))=="/Form":
                    childres=target.get("/Resources",res)
                    walk(target,childres,path+[[list(key),oi,name,list(target.objgen)]],slot,ancestors+(key,))
    for slot,st in enumerate(roots):
        walk(st,resources,[],slot,())
    combined=parse(page)
    combined_shows=[(op,i,h) for _,op,i,h in shows(combined)]
    combined_ops=["INLINE_IMAGE" if isinstance(i,pikepdf.ContentStreamInlineImage) else str(i.operator) for i in combined]
    need(root_shows==combined_shows and root_ops==combined_ops,"ROOT_COALESCED_DISAGREEMENT")
    return {"status":"OBSERVED","operators":dict(counts),"stream_visits":len(visits),
            "text_string_operands":len(code_rows),"operand_bytes":sum(len(r[-1])//2 for r in code_rows),
            "typed_record_sha256":sha(json.dumps({"visits":visits,"rows":code_rows},sort_keys=True).encode()),
            "original_lexical_identity":"NOT_EVALUATED","font_state":"NOT_EVALUATED"}


def fixture(content):
    return authored_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [4 0 R] >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
        stream(content)])


def authored_controls():
    raw=br"BT /F1 12 Tf (A\000B) Tj [<80FF> 10 (C\050\051)] TJ (D) ' 0 0 <00FF> " + b'" ET'
    image=b"q BI /W 1 /H 1 /CS /G /BPC 8 ID \x7f\nEI Q"
    data=fixture(raw+b"\n"+image)
    with pikepdf.Pdf.open(BytesIO(data),attempt_recovery=False) as doc:
        page=doc.pages[0]
        instructions=parse(page)
        got=[h for _,_,_,h in shows(instructions)]
        need(got==["410042","80FF","432829","44","00FF"],"AUTHORED_BINARY_MISMATCH:"+repr(got))
        report=page_probe(page)
        need(report["operators"].get("INLINE_IMAGE")==1,"AUTHORED_INLINE_IMAGE")
        need(not doc.get_warnings(),"AUTHORED_QPDF_WARNING")
    return {"status":"PASS","raw_hex":got,"inline_images":1}


def run(root):
    need(pikepdf.__version__==VERSION,"ENGINE_VERSION")
    controls=authored_controls()
    manifest=json.loads((ROOT/"rev04e05z_g1/manifest.json").read_text(encoding="utf-8"))
    rows=[]
    for ident,name,version,role,n,size,expected in manifest["papers"]:
        data=(root/name).read_bytes()
        need(len(data)==size and sha(data)==expected and role=="generalization_check","SOURCE_DRIFT")
        with pikepdf.Pdf.open(BytesIO(data),attempt_recovery=False,suppress_warnings=True) as doc:
            need(len(doc.pages)==n and not doc.is_encrypted,"PAGE_COUNT_OR_ENCRYPTION")
            for p,page in enumerate(doc.pages,1):
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    try:
                        result=page_probe(page)
                    except Exception as exc:
                        result={"status":"UNSUPPORTED","reason":type(exc).__name__+":"+str(exc)[:240]}
                warn=[str(w.message)[:240] for w in caught]+[str(w)[:240] for w in doc.get_warnings()]
                if warn:
                    result["warnings"]=warn
                    result["status"]="WARNING"
                result.update(paper=ident,page=p,source_sha256=expected)
                rows.append(result)
                print("QPDF_PAGE "+json.dumps(result,sort_keys=True),flush=True)
    need(len(rows)==69,"CORPUS_DENOMINATOR")
    counts=dict(Counter(r["status"] for r in rows))
    return {"revision":"G02-06F-R2-QPDF-CANDIDATE","pikepdf_version":pikepdf.__version__,
            "qpdf_version":getattr(pikepdf,"__libqpdf_version__","UNKNOWN"),
            "authored":controls,"status":"PASS" if counts.get("OBSERVED")==69 else "FAIL",
            "scope":"Typed syntax qualification only; no production approval",
            "pages":69,"statuses":counts,"rows":rows,"unicode_accuracy":"NOT_EVALUATED",
            "original_lexical_completeness":"NOT_EVALUATED","security_approval":"NOT_EVALUATED"}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_root",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    install_limits(1024*1024*1024,120,64*1024*1024)
    report=run(args.pdf_root)
    args.output.write_text(json.dumps(report,indent=2,sort_keys=True),encoding="utf-8")
    print("QPDF_FINAL "+json.dumps({k:v for k,v in report.items() if k!="rows"},sort_keys=True),flush=True)
    raise SystemExit(0 if report["status"]=="PASS" else 1)
