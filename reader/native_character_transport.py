"""Opt-in bounded native normalized text operand transport, isolated worker.

Never feed arbitrary PDF syntax to this decoder. Its input is the byte output
of the pinned MuPDF buffer processor. Original offsets are not inferred.
"""
import base64
import hashlib
import re
import json
import sys
import subprocess
import tempfile
import pymupdf
from reader.character_observation import canonical
from reader.pdf_reader import PDFReader
class Unsupported(ValueError):
    pass


def require(condition,reason):
    if not condition:
        raise Unsupported(reason)


ARITY={b"BT":0,b"ET":0,b"Tf":2,b"Tr":1,b"Tm":6,b"Td":2,b"TD":2,
       b"T*":0,b"TL":1,b"Tc":1,b"Tw":1,b"Tz":1,b"Ts":1,
       b"Tj":1,b"TJ":1,b"'":1,b'"':3}
SHOW={b"Tj",b"TJ",b"'",b'"'}


m=pymupdf.mupdf


def normalize(data,page_number,*,raw=False):
    with pymupdf.open(stream=data,filetype="pdf") as doc:
        pdf=m.pdf_document_from_fz_document(doc.this)
        obj=m.pdf_lookup_page_obj(pdf,page_number-1)
        res=m.pdf_dict_gets(obj,"Resources")
        contents=m.pdf_dict_gets(obj,"Contents")
        buf=m.FzBuffer(1024)
        proc=m.pdf_new_buffer_processor(buf,1,1)
        cookie=m.FzCookie()
        if raw:
            m.pdf_process_raw_contents(proc,pdf,contents,cookie)
        else:
            m.pdf_process_contents(proc,pdf,res,contents,cookie)
        m.pdf_close_processor(proc)
        return {"status":"OBSERVED" if not cookie.errors() and not cookie.incomplete() else "REJECTED",
                "normalized_bytes":m.fz_buffer_extract_copy(buf)}


MAX_BYTES=2_000_000
MAX_TOKENS=100_000
TOKEN=re.compile(rb"(?P<ws>[\x00\t\n\f\r ]+)|(?P<hex><[0-9A-Fa-f]*>)|(?P<literal>\((?:[\x20-\x27\x2a-\x5b\x5d-\x7e]|\\[()\\nrtbf])*\))|(?P<name>/[A-Za-z0-9_.-]+)|(?P<number>[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))|(?P<array>[\[\]])|(?P<operator>T\*|[A-Za-z]+|['\"])")
ESC={b"n":b"\n",b"r":b"\r",b"t":b"\t",b"b":b"\b",b"f":b"\f",b"(":b"(",b")":b")",b"\\":b"\\"}


def decode_normalized(data):
    require(isinstance(data,bytes) and len(data)<=MAX_BYTES,"NORMALIZED_BYTE_LIMIT")
    active=False
    font=None
    operands=[]
    array=None
    rows=[]
    pos=oi=ntok=0
    while pos<len(data):
        m=TOKEN.match(data,pos)
        require(m is not None,"UNSUPPORTED_NORMALIZED_TOKEN")
        pos=m.end()
        kind=m.lastgroup
        if kind=="ws":
            continue
        ntok+=1
        require(ntok<=MAX_TOKENS,"NORMALIZED_TOKEN_LIMIT")
        token=m.group()
        if kind=="hex":
            raw=token[1:-1]
            require(len(raw)%2==0,"NONCANONICAL_HEX")
            value=("string",bytes.fromhex(raw.decode("ascii")))
        elif kind=="literal":
            raw=re.sub(rb"\\([()\\nrtbf])",lambda x:ESC[x[1]],token[1:-1])
            value=("string",raw)
        elif kind in ("name","number"):
            value=(kind,token)
        elif kind=="array":
            if token==b"[":
                require(array is None,"NESTED_ARRAY")
                array=[]
            else:
                require(array is not None,"UNBALANCED_ARRAY")
                operands.append(("array",array))
                array=None
            continue
        else:
            require(array is None,"OPERATOR_IN_ARRAY")
            op=token
            require(op in ARITY,"UNSUPPORTED_NORMALIZED_OPERATOR")
            require(len(operands)==ARITY[op],"OPERAND_ARITY")
            if op==b"BT":
                require(not active,"NESTED_BT")
                active=True
            elif op==b"ET":
                require(active,"UNBALANCED_ET")
                active=False
            else:
                require(active,"OUTSIDE_TEXT_OBJECT")
                if op==b"Tf":
                    require([v[0] for v in operands]==["name","number"],"FONT_OPERANDS")
                    font=operands[0][1].decode("ascii")
                elif op in SHOW:
                    require(font is not None,"MISSING_FONT")
                    if op==b"TJ":
                        require(operands[0][0]=="array","TJ_OPERAND")
                        require(all(v[0] in ("number","string") for v in operands[0][1]),"TJ_ITEM")
                        parts=[(i,v[1]) for i,v in enumerate(operands[0][1]) if v[0]=="string"]
                    else:
                        index=2 if op==b'"' else 0
                        require([v[0] for v in operands]==(["number","number","string"] if index else ["string"]),"SHOW_OPERANDS")
                        parts=[(index,operands[index][1])]
                    for index,raw in parts:
                        rows.append({"normalized_operator_index":oi,"operator":op.decode("ascii"),
                                     "operand_index":index,"font_resource":font,
                                     "string_hex":raw.hex().upper(),"byte_count":len(raw)})
                else:
                    require(all(v[0]=="number" for v in operands),"TEXT_STATE_OPERANDS")
            oi+=1
            operands=[]
            continue
        if array is not None:
            array.append(value)
        else:
            operands.append(value)
    require(not active and array is None and not operands,"INCOMPLETE_NORMALIZED_STATE")
    return rows


def _extract(data,page_number):
    if not isinstance(data,bytes) or type(page_number) is not int or page_number<1:
        raise ValueError("Invalid input")
    out={"source_sha256":hashlib.sha256(data).hexdigest(),"page":page_number,
         "status":"UNSUPPORTED","reason":None,"stream":None,"normalized_b64":None,"rows":[],
         "original_operator_identity":"NOT_EVALUATED","unicode_mapping":"NOT_EVALUATED",
         "engine_version":pymupdf.VersionBind,"schema_version":"1.0"}
    try:
        require(0<len(data)<=MAX_BYTES and data.startswith(b"%PDF-"),"SOURCE_LIMIT")
        with pymupdf.open(stream=data,filetype="pdf") as doc:
            PDFReader()._check(doc)
            require(not doc.is_repaired and page_number<=len(doc),"UNSUPPORTED_DOCUMENT")
            page=doc[page_number-1]
            kind,ref=doc.xref_get_key(page.xref,"Contents")
            require(kind=="xref" and re.fullmatch(r"[1-9][0-9]* 0 R",ref) is not None,"SINGLE_STREAM_REQUIRED")
            xref=int(ref.split()[0])
            require(doc.xref_is_stream(xref),"SINGLE_STREAM_REQUIRED")
            decoded=doc.xref_stream(xref)
            require(len(decoded)<=MAX_BYTES,"DECODED_BYTE_LIMIT")
            out["stream"]={"xref":xref,"generation":0,"decoded_sha256":hashlib.sha256(decoded).hexdigest()}
        standard=normalize(data,page_number)
        raw=normalize(data,page_number,raw=True)
        require(standard["status"]==raw["status"]=="OBSERVED","NATIVE_PROCESSOR_ERROR")
        norm=standard["normalized_bytes"]
        require(norm==raw["normalized_bytes"],"NATIVE_ROUTE_DISAGREEMENT")
        rows=decode_normalized(norm)
        out.update(status="CONDITIONAL_MATCH",normalized_b64=base64.b64encode(norm).decode("ascii"),rows=rows)
    except Unsupported as exc:
        out["reason"]=str(exc)
    except Exception:
        out["reason"]="NATIVE_PROCESSOR_EXCEPTION"
    return out


MAX_OUTPUT=16*1024*1024
WORKER_TIMEOUT=10


def _rejected(data,page,reason):
    return {"source_sha256":hashlib.sha256(data).hexdigest(),"page":page,
            "status":"UNSUPPORTED","reason":reason,"stream":None,
            "normalized_b64":None,"rows":[],"original_operator_identity":"NOT_EVALUATED",
            "unicode_mapping":"NOT_EVALUATED","engine_version":pymupdf.VersionBind,
            "schema_version":"1.0"}


def capture_operands(data,page_number):
    """Opt-in normalized operand evidence; no original source-code identity claim.

    A subprocess limits effects of native parser failures. This is not a security
    sandbox; ordinary ingestion and character observation remain independent.
    """
    if not isinstance(data,bytes) or type(page_number) is not int or page_number<1:
        raise ValueError("Invalid input")
    if not 0<len(data)<=MAX_BYTES or not data.startswith(b"%PDF-"):
        return _rejected(data,page_number,"SOURCE_LIMIT")
    if sys.platform!="linux":
        return _rejected(data,page_number,"UNSUPPORTED_PLATFORM")
    if pymupdf.VersionBind!="1.26.7":
        return _rejected(data,page_number,"UNSUPPORTED_ENGINE_VERSION")
    try:
        with tempfile.TemporaryFile() as output:
            result=subprocess.run([sys.executable,"-I","-m","reader.native_character_transport",
                                   str(page_number)],input=data,stdout=output,
                                  stderr=subprocess.DEVNULL,timeout=WORKER_TIMEOUT,check=False)
            if result.returncode!=0:
                return _rejected(data,page_number,"WORKER_FAILED")
            output.seek(0)
            encoded=output.read(MAX_OUTPUT+1)
        if len(encoded)>MAX_OUTPUT:
            return _rejected(data,page_number,"WORKER_OUTPUT_LIMIT")
        record=json.loads(encoded)
        if (not isinstance(record,dict) or record.get("source_sha256")!=hashlib.sha256(data).hexdigest()
            or record.get("page")!=page_number or record.get("schema_version")!="1.0"
            or record.get("engine_version")!=pymupdf.VersionBind
            or record.get("status") not in ("CONDITIONAL_MATCH","UNSUPPORTED")
            or not isinstance(record.get("rows"),list)
            or (record["status"]=="UNSUPPORTED" and record["rows"])):
            return _rejected(data,page_number,"INVALID_WORKER_RESPONSE")
        return record
    except subprocess.TimeoutExpired:
        return _rejected(data,page_number,"WORKER_TIMEOUT")
    except (OSError,ValueError,UnicodeError):
        return _rejected(data,page_number,"WORKER_FAILED")


def verify(record,data,page_number):
    if canonical(record)!=canonical(capture_operands(data,page_number)):
        raise ValueError("Normalized operand evidence mismatch")
    return True


def _worker():
    # Linux-only hard limits apply before reading or decoding PDF bytes.
    import resource
    resource.setrlimit(resource.RLIMIT_AS,(768*1024*1024,768*1024*1024))
    resource.setrlimit(resource.RLIMIT_CPU,(5,5))
    resource.setrlimit(resource.RLIMIT_FSIZE,(MAX_OUTPUT,MAX_OUTPUT))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    data=sys.stdin.buffer.read(MAX_BYTES+1)
    page=int(sys.argv[1])
    if len(data)>MAX_BYTES:
        raise ValueError("Source limit")
    record=_extract(data,page)
    sys.stdout.write(canonical(record))


if __name__=="__main__":
    _worker()
