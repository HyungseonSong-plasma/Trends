"""Version 2 opt-in native normalized operand evidence; not lexical PDF parsing."""
import base64
import hashlib
import json
import re
import sys
import subprocess
import tempfile
from reader.native_worker_limits import supported_platform,install_limits,write_record
from dataclasses import dataclass,replace

import pymupdf
from reader.pdf_reader import PDFReader
from reader.character_observation import canonical,MAX_SOURCE_BYTES
from reader.native_character_transport import TOKEN,ESC,ARITY,SHOW,require,Unsupported

m=pymupdf.mupdf
# Reuse the qualified normalized-token grammar; extend starred path operators.
TOKEN2=re.compile(TOKEN.pattern.replace(rb"T\*|[A-Za-z]+",rb"[A-Za-z]+\*?"))
MAX_STREAM_BYTES=8*1024*1024
MAX_TOTAL_BYTES=32*1024*1024
MAX_TOKENS=300_000
MAX_VISITS=1024
MAX_DEPTH=16
MAX_OUTPUT=64*1024*1024
TIMEOUT=20
GRAPHICS={b"cm":6,b"w":1,b"J":1,b"j":1,b"M":1,b"i":1,b"m":2,b"l":2,
          b"c":6,b"v":4,b"y":4,b"h":0,b"re":4,b"S":0,b"s":0,b"f":0,b"F":0,
          b"f*":0,b"B":0,b"B*":0,b"b":0,b"b*":0,b"n":0,b"W":0,b"W*":0,
          b"G":1,b"g":1,b"RG":3,b"rg":3,b"K":4,b"k":4}
# General graphics state and color operators are permitted in text objects.
TEXT_GRAPHICS={b"w",b"J",b"j",b"M",b"i",b"d",b"ri",b"gs",
               b"G",b"g",b"RG",b"rg",b"K",b"k",b"CS",b"cs",b"SC",b"sc",b"SCN",b"scn"}
VARIABLE_COLOR={b"SC",b"sc",b"SCN",b"scn"}
OPS={**ARITY,**GRAPHICS,b"q":0,b"Q":0,b"Do":1,b"d":2,b"ri":1,
     b"gs":1,b"CS":1,b"cs":1,**dict.fromkeys(VARIABLE_COLOR,None)}


def operations(data):
    """Decode only the native serializer's restricted output grammar."""
    require(len(data)<=MAX_TOTAL_BYTES,"NORMALIZED_BYTE_LIMIT")
    pos=count=0
    args=[]
    array=None
    result=[]
    while pos<len(data):
        match=TOKEN2.match(data,pos)
        require(match is not None,"UNSUPPORTED_NORMALIZED_TOKEN")
        pos=match.end()
        kind=match.lastgroup
        tok=match.group()
        if kind=="ws":
            continue
        count+=1
        require(count<=MAX_TOKENS,"TOKEN_LIMIT")
        if kind=="hex":
            require((len(tok)-2)%2==0,"NONCANONICAL_HEX")
            val=("string",bytes.fromhex(tok[1:-1].decode("ascii")))
        elif kind=="literal":
            val=("string",re.sub(rb"\\([()\\nrtbf])",lambda x:ESC[x[1]],tok[1:-1]))
        elif kind in ("name","number"):
            val=(kind,tok)
        elif kind=="array":
            if tok==b"[":
                require(array is None,"NESTED_ARRAY")
                array=[]
            else:
                require(array is not None,"UNBALANCED_ARRAY")
                args.append(("array",tuple(array)))
                array=None
            continue
        else:
            require(array is None and tok in OPS,"UNSUPPORTED_NORMALIZED_OPERATOR:"+tok.decode("ascii"))
            require((1<=len(args)<=32) if OPS[tok] is None else len(args)==OPS[tok],
                    "OPERAND_ARITY:"+tok.decode("ascii"))
            result.append((tok,tuple(args)))
            args=[]
            continue
        (array if array is not None else args).append(val)
    require(array is None and not args,"INCOMPLETE_NORMALIZED_OPERANDS")
    return result


def ref_id(ref):
    require(m.pdf_is_indirect(ref),"DIRECT_RESOURCE_OR_STREAM")
    return [m.pdf_to_num(ref),m.pdf_to_gen(ref)]


def native_normalize(pdf,res,ref):
    buf=m.FzBuffer(1024)
    proc=m.pdf_new_buffer_processor(buf,1,1)
    cookie=m.FzCookie()
    m.pdf_process_contents(proc,pdf,res,ref,cookie)
    m.pdf_close_processor(proc)
    require(not cookie.errors() and not cookie.incomplete(),"NATIVE_PROCESSOR_ERROR")
    data=m.fz_buffer_extract_copy(buf)
    require(len(data)<=MAX_TOTAL_BYTES,"NORMALIZED_BYTE_LIMIT")
    return data


@dataclass
class State:
    active:bool=False
    font:object=None
    mode:int=0


def rejected(data,page,reason):
    return {"schema_version":"2.0","engine_version":pymupdf.VersionBind,
            "source_sha256":hashlib.sha256(data).hexdigest(),"page":page,
            "status":"UNSUPPORTED","reason":reason,"streams":[],"rows":[],
            "image_invocations":[],"original_operator_identity":"NOT_EVALUATED",
            "unicode_mapping":"NOT_EVALUATED"}


def _extract(data,page_number):
    out=rejected(data,page_number,None)
    visits=[]
    rows=[]
    images=[]
    total=0
    try:
        with pymupdf.open(stream=data,filetype="pdf") as doc:
            PDFReader()._check(doc)
            require(not doc.is_repaired and 1<=page_number<=len(doc),"UNSUPPORTED_DOCUMENT")
            pdf=m.pdf_document_from_fz_document(doc.this)
            page=m.pdf_lookup_page_obj(pdf,page_number-1)
            resources=m.pdf_dict_gets_inheritable(page,"Resources")
            require(m.pdf_is_dict(resources),"MISSING_RESOURCES")
            contents=m.pdf_dict_gets(page,"Contents")
            refs=([m.pdf_array_get(contents,i) for i in range(m.pdf_array_len(contents))]
                  if m.pdf_is_array(contents) else [contents])
            require(0<len(refs)<=MAX_VISITS,"STREAM_COUNT_LIMIT")
            def load(ref,res,slot,path):
                nonlocal total
                rid=ref_id(ref)
                require(m.pdf_is_stream(ref),"CONTENT_NOT_STREAM")
                require(len(visits)<MAX_VISITS,"VISIT_LIMIT")
                decoded=m.fz_buffer_extract_copy(m.pdf_load_stream(ref))
                require(len(decoded)<=MAX_STREAM_BYTES,"STREAM_BYTE_LIMIT")
                norm=native_normalize(pdf,res,ref)
                require(len(norm)<=MAX_STREAM_BYTES,"STREAM_BYTE_LIMIT")
                total+=len(decoded)+len(norm)
                require(total<=MAX_TOTAL_BYTES,"TOTAL_BYTE_LIMIT")
                visits.append({"slot":slot,"path":path,"stream":rid,
                    "decoded_sha256":hashlib.sha256(decoded).hexdigest(),
                    "normalized_sha256":hashlib.sha256(norm).hexdigest(),
                    "normalized_b64":base64.b64encode(norm).decode("ascii")})
                return operations(norm)
            def process(ref,res,slot,path,ancestors,state,stack,ops=None):
                rid=ref_id(ref)
                require(len(path)<=MAX_DEPTH and tuple(rid) not in ancestors,"FORM_CYCLE_OR_DEPTH")
                if ops is None:
                    ops=load(ref,res,slot,path)
                for oi,(op,args) in enumerate(ops):
                    kinds=[v[0] for v in args]
                    if op==b"BT":
                        require(not state.active,"NESTED_BT")
                        state.active=True
                    elif op==b"ET":
                        require(state.active,"UNBALANCED_ET")
                        state.active=False
                    elif op in (b"q",b"Q",b"Do") or op in GRAPHICS or op in TEXT_GRAPHICS:
                        require(not state.active or op in TEXT_GRAPHICS,"GRAPHICS_IN_TEXT:"+op.decode("ascii"))
                        if op==b"q":
                            require(len(stack)<MAX_VISITS,"GRAPHICS_STACK_LIMIT")
                            stack.append(replace(state))
                        elif op==b"Q":
                            require(bool(stack),"UNBALANCED_Q")
                            saved=stack.pop()
                            state.font,state.mode=saved.font,saved.mode
                        elif op==b"Do":
                            require(kinds==["name"],"XOBJECT_OPERAND")
                            name=args[0][1][1:].decode("ascii")
                            child=m.pdf_dict_gets(m.pdf_dict_gets(res,"XObject"),name)
                            cid=ref_id(child)
                            subtype=m.pdf_to_name(m.pdf_dict_gets(child,"Subtype"))
                            cp=path+[{"caller_stream":rid,"normalized_operator_index":oi,
                                      "name":"/"+name,"object":cid}]
                            if subtype=="Image":
                                images.append({"slot":slot,"path":cp})
                            elif subtype=="Form":
                                childres=m.pdf_dict_gets(child,"Resources")
                                if m.pdf_is_null(childres):
                                    childres=res
                                require(m.pdf_is_dict(childres),"INVALID_FORM_RESOURCES")
                                cs=replace(state)
                                cstack=[]
                                process(child,childres,slot,cp,ancestors+(tuple(rid),),cs,cstack)
                                require(not cs.active and not cstack,"UNBALANCED_FORM_STATE")
                            else:
                                raise Unsupported("UNSUPPORTED_XOBJECT")
                        elif op==b"gs":
                            require(kinds==["name"],"EXTGSTATE_OPERAND")
                            name=args[0][1][1:].decode("ascii")
                            gs=m.pdf_dict_gets(m.pdf_dict_gets(res,"ExtGState"),name)
                            require(m.pdf_is_dict(gs),"UNKNOWN_EXTGSTATE")
                            mask=m.pdf_dict_gets(gs,"SMask")
                            require(m.pdf_is_null(mask) or (m.pdf_is_name(mask) and
                                    m.pdf_to_name(mask)=="None"),"UNSUPPORTED_SOFT_MASK")
                            f=m.pdf_dict_gets(gs,"Font")
                            if not m.pdf_is_null(f):
                                require(m.pdf_is_array(f) and m.pdf_array_len(f)==2,
                                        "EXTGSTATE_FONT_OPERANDS")
                                font=m.pdf_array_get(f,0)
                                size=m.pdf_array_get(f,1)
                                require(m.pdf_is_dict(font) and m.pdf_is_number(size),"EXTGSTATE_FONT_OPERANDS")
                                state.font=("@ExtGState/"+name,ref_id(font))
                        elif op in (b"CS",b"cs"):
                            require(kinds==["name"],"COLORSPACE_OPERAND")
                            name=args[0][1][1:].decode("ascii")
                            require(name!="Pattern","UNSUPPORTED_PATTERN_COLORSPACE")
                            if name not in ("DeviceGray","DeviceRGB","DeviceCMYK"):
                                color=m.pdf_dict_gets(m.pdf_dict_gets(res,"ColorSpace"),name)
                                require(not m.pdf_is_null(color),"UNKNOWN_COLORSPACE")
                                if m.pdf_is_array(color):
                                    require(m.pdf_array_len(color)>0 and
                                            m.pdf_to_name(m.pdf_array_get(color,0))!="Pattern",
                                            "UNSUPPORTED_PATTERN_COLORSPACE")
                                else:
                                    require(m.pdf_is_name(color) and m.pdf_to_name(color) in
                                            ("DeviceGray","DeviceRGB","DeviceCMYK"),"UNSUPPORTED_COLORSPACE")
                        elif op in VARIABLE_COLOR:
                            require(all(k=="number" for k in kinds),"UNSUPPORTED_PATTERN_OR_COLOR_OPERANDS")
                        elif op==b"d":
                            require(kinds==["array","number"] and all(v[0]=="number" for v in args[0][1]),"DASH_OPERANDS")
                        elif op==b"ri":
                            require(kinds==["name"],"RENDER_INTENT_OPERAND")
                        else:
                            require(all(k=="number" for k in kinds),"GRAPHICS_OPERANDS")
                    else:
                        require(state.active,"TEXT_OUTSIDE_BT")
                        if op==b"Tf":
                            require(kinds==["name","number"],"FONT_OPERANDS")
                            name=args[0][1][1:].decode("ascii")
                            font=m.pdf_dict_gets(m.pdf_dict_gets(res,"Font"),name)
                            require(m.pdf_is_dict(font),"UNKNOWN_FONT")
                            state.font=("/"+name,ref_id(font))
                        elif op==b"Tr":
                            require(kinds==["number"] and args[0][1] in tuple(str(i).encode() for i in range(8)),"RENDER_MODE")
                            state.mode=int(args[0][1])
                        elif op in SHOW:
                            require(state.font is not None,"MISSING_FONT")
                            if op==b"TJ":
                                require(kinds==["array"] and all(v[0] in ("number","string") for v in args[0][1]),"TJ_OPERANDS")
                                parts=[(i,v[1]) for i,v in enumerate(args[0][1]) if v[0]=="string"]
                            else:
                                index=2 if op==b'"' else 0
                                require(kinds==(["number","number","string"] if index else ["string"]),"SHOW_OPERANDS")
                                parts=[(index,args[index][1])]
                            for index,raw in parts:
                                require(len(rows)<MAX_TOKENS,"ROW_LIMIT")
                                rows.append({"slot":slot,"path":path,"stream":rid,
                                    "normalized_operator_index":oi,"operator":op.decode("ascii"),
                                    "operand_index":index,"font_resource":state.font[0],
                                    "font":state.font[1],"render_mode":state.mode,
                                    "string_hex":raw.hex().upper(),"byte_count":len(raw)})
                        else:
                            require(all(k=="number" for k in kinds),"TEXT_STATE_OPERANDS")
            # Compare operation sequences, not incidental whitespace between streams.
            root_ops=[load(ref,resources,slot,[]) for slot,ref in enumerate(refs)]
            combined=operations(native_normalize(pdf,resources,contents))
            require([op for ops in root_ops for op in ops]==combined,"PAGE_STREAM_NORMALIZATION_DISAGREEMENT")
            state=State()
            stack=[]
            for slot,(ref,ops) in enumerate(zip(refs,root_ops,strict=True)):
                process(ref,resources,slot,[],(),state,stack,ops)
            require(not state.active and not stack,"UNBALANCED_PAGE_STATE")
        out.update(status="CONDITIONAL_MATCH",reason=None,streams=visits,rows=rows,image_invocations=images)
    except Unsupported as exc:
        out["reason"]=str(exc)
    except Exception:
        out["reason"]="NATIVE_PROCESSOR_EXCEPTION"
    return out


def capture_stream_operands(data,page_number):
    if not isinstance(data,bytes) or type(page_number) is not int or page_number<1:
        raise ValueError("Invalid input")
    if not 0<len(data)<=MAX_SOURCE_BYTES or not data.startswith(b"%PDF-"):
        return rejected(data,page_number,"SOURCE_LIMIT")
    if not supported_platform() or pymupdf.VersionBind!="1.26.7":
        return rejected(data,page_number,"UNSUPPORTED_PLATFORM_OR_ENGINE")
    try:
        with tempfile.TemporaryFile() as output:
            result=subprocess.run([sys.executable,"-I","-m","reader.native_character_streams",str(page_number)],
                                  input=data,stdout=output,stderr=subprocess.DEVNULL,timeout=TIMEOUT,check=False)
            if result.returncode:
                return rejected(data,page_number,"WORKER_FAILED")
            output.seek(0)
            encoded=output.read(MAX_OUTPUT+1)
        if len(encoded)>MAX_OUTPUT:
            return rejected(data,page_number,"WORKER_OUTPUT_LIMIT")
        r=json.loads(encoded)
        if (not isinstance(r,dict) or r.get("source_sha256")!=hashlib.sha256(data).hexdigest()
                or r.get("page")!=page_number or r.get("schema_version")!="2.0"
                or r.get("engine_version")!=pymupdf.VersionBind
                or r.get("status") not in ("CONDITIONAL_MATCH","UNSUPPORTED")
                or any(not isinstance(r.get(k),list) for k in ("rows","streams","image_invocations"))
                or (r["status"]=="UNSUPPORTED" and any(r[k] for k in ("rows","streams","image_invocations")))):
            return rejected(data,page_number,"INVALID_WORKER_RESPONSE")
        return r
    except subprocess.TimeoutExpired:
        return rejected(data,page_number,"WORKER_TIMEOUT")
    except (OSError,ValueError,UnicodeError):
        return rejected(data,page_number,"WORKER_FAILED")


def verify(record,data,page_number):
    if canonical(record)!=canonical(capture_stream_operands(data,page_number)):
        raise ValueError("Stream operand evidence mismatch")
    return True


def _worker():
    install_limits(1024*1024*1024,10,MAX_OUTPUT)
    data=sys.stdin.buffer.read(MAX_SOURCE_BYTES+1)
    page=int(sys.argv[1])
    if len(data)>MAX_SOURCE_BYTES:
        raise ValueError("Source limit")
    write_record(canonical(_extract(data,page)),MAX_OUTPUT)


if __name__=="__main__":
    _worker()
