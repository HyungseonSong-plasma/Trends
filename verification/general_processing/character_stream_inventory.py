"""Trusted authored fixture traversal of page streams and Form invocations."""
import base64
import hashlib
from io import BytesIO
from dataclasses import dataclass,replace

from pypdf import PdfReader
from pypdf.generic import (ContentStream,IndirectObject,StreamObject,ArrayObject,
                           NumberObject,FloatObject,NameObject)
from .source_character_inventory import ARITY,SHOW,require,Unsupported,string_bytes
from .declared_character_mapping import font_mapping
from document.evidence import canonical

MAX_DEPTH=16
MAX_INVOCATIONS=1024
MAX_BYTES=2_000_000
MAX_CODES=100_000
OPERATORS={**ARITY,b"q":0,b"Q":0,b"cm":6,b"Do":1}


@dataclass
class State:
    active:bool=False
    font:object=None
    mode:int=0


def identity(ref):
    require(isinstance(ref,IndirectObject),"DIRECT_STREAM_OR_RESOURCE")
    return [ref.idnum,ref.generation]


def walk(data,page_number,*,trusted_fixture=False):
    if trusted_fixture is not True:
        raise ValueError("Trusted authored fixtures required")
    if not isinstance(data,bytes) or type(page_number) is not int or page_number<1:
        raise ValueError("Invalid input")
    out={"source_sha256":hashlib.sha256(data).hexdigest(),"page":page_number,
         "status":"UNSUPPORTED","reason":None,"streams":[],"occurrences":[]}
    visits=[]
    rows=[]
    budget=0
    font_cache={}
    try:
        reader=PdfReader(BytesIO(data),strict=True)
        require(not reader.is_encrypted and page_number<=len(reader.pages),"UNSUPPORTED_DOCUMENT")
        page=reader.pages[page_number-1]
        require("/Contents" in page and "/Resources" in page,"MISSING_CONTENT_OR_RESOURCES")
        content=page.raw_get("/Contents")
        resolved=content.get_object()
        streams=list(resolved) if isinstance(resolved,ArrayObject) else [content]
        require(bool(streams),"EMPTY_CONTENT_ARRAY")
        def process(ref,resources,state,stack,slot,path,ancestors):
            nonlocal budget
            rid=identity(ref)
            require(len(path)<=MAX_DEPTH,"FORM_DEPTH_LIMIT")
            require(tuple(rid) not in ancestors,"FORM_CYCLE")
            require(len(visits)<MAX_INVOCATIONS,"INVOCATION_LIMIT")
            stream=ref.get_object()
            require(isinstance(stream,StreamObject),"CONTENT_NOT_STREAM")
            decoded=stream.get_data()
            budget+=len(decoded)
            require(budget<=MAX_BYTES,"DECODED_BYTE_LIMIT")
            visits.append({"slot":slot,"path":path,"stream":rid,
                           "decoded_sha256":hashlib.sha256(decoded).hexdigest(),
                           "decoded_b64":base64.b64encode(decoded).decode("ascii")})
            ops=ContentStream(stream,reader).operations
            for oi,(args,op) in enumerate(ops):
                require(op in OPERATORS,"UNSUPPORTED_OPERATOR:"+op.decode("ascii","replace"))
                require(len(args)==OPERATORS[op],"INVALID_OPERAND_COUNT")
                if op==b"BT":
                    require(not state.active,"NESTED_BT")
                    state.active=True
                elif op==b"ET":
                    require(state.active,"UNBALANCED_ET")
                    state.active=False
                elif op in (b"q",b"Q",b"cm",b"Do"):
                    require(not state.active,"GRAPHICS_OPERATOR_IN_BT")
                    if op==b"q":
                        stack.append(replace(state))
                    elif op==b"Q":
                        require(bool(stack),"UNBALANCED_Q")
                        saved=stack.pop()
                        state.font,state.mode=saved.font,saved.mode
                    elif op==b"Do":
                        name=args[0]
                        require(isinstance(name,NameObject),"INVALID_FORM_NAME")
                        xobjs=resources.get("/XObject")
                        require(xobjs is not None and name in xobjs.get_object(),"UNKNOWN_FORM")
                        form_ref=xobjs.get_object().raw_get(name)
                        form_id=identity(form_ref)
                        form=form_ref.get_object()
                        require(form.get("/Subtype")=="/Form","UNSUPPORTED_XOBJECT")
                        child_resources=form["/Resources"] if "/Resources" in form else resources
                        child=replace(state)
                        child_stack=[]
                        child_path=path+[{"caller_stream":rid,"operator_index":oi,
                                           "name":str(name),"form":form_id}]
                        process(form_ref,child_resources,child,child_stack,slot,child_path,
                                ancestors+(tuple(rid),))
                        require(not child.active and not child_stack,"UNBALANCED_FORM_STATE")
                else:
                    require(state.active,"TEXT_OPERATOR_OUTSIDE_BT")
                    if op==b"Tf":
                        name=args[0]
                        fonts=resources.get("/Font")
                        require(isinstance(name,NameObject) and fonts is not None and name in fonts.get_object(),"UNKNOWN_FONT")
                        font_ref=fonts.get_object().raw_get(name)
                        fid=identity(font_ref)
                        key=tuple(fid)
                        if key not in font_cache:
                            font_cache[key]=font_mapping(font_ref.get_object())
                        state.font=(str(name),fid,font_cache[key])
                    elif op==b"Tr":
                        require(isinstance(args[0],NumberObject) and 0<=args[0]<=7,"INVALID_RENDER_MODE")
                        state.mode=int(args[0])
                    elif op in SHOW:
                        require(state.font is not None,"MISSING_ACTIVE_FONT")
                        name,fid,(width,table,method)=state.font
                        if op==b"TJ":
                            require(isinstance(args[0],ArrayObject),"INVALID_TJ")
                            strings=[(i,string_bytes(v)) for i,v in enumerate(args[0])
                                     if not isinstance(v,(NumberObject,FloatObject))]
                        else:
                            pos=2 if op==b'"' else 0
                            strings=[(pos,string_bytes(args[pos]))]
                        for operand,raw in strings:
                            require(len(raw)%width==0,"INCOMPLETE_SOURCE_CODE")
                            for offset in range(0,len(raw),width):
                                require(len(rows)<MAX_CODES,"CODE_LIMIT")
                                code=raw[offset:offset+width]
                                value=table.get(code)
                                rows.append({"slot":slot,"path":path,"stream":rid,"operator_index":oi,
                                             "operator":op.decode("ascii"),"operand_index":operand,
                                             "byte_offset":offset,"font_resource":name,"font":fid,
                                             "render_mode":state.mode,"source_code_hex":code.hex().upper(),
                                             "mapping_method":method,
                                             "mapping_status":"MAPPED" if value is not None else "UNKNOWN",
                                             "unicode_codepoints":None if value is None else list(map(ord,value))})
        state=State()
        stack=[]
        for slot,ref in enumerate(streams):
            process(ref,page["/Resources"],state,stack,slot,[],())
        require(not state.active and not stack,"UNBALANCED_PAGE_STATE")
        out.update(status="PASS",streams=visits,occurrences=rows)
    except Unsupported as exc:
        out["reason"]=str(exc)
    return out


def verify(record,data,page,*,trusted_fixture=False):
    if canonical(record)!=canonical(walk(data,page,trusted_fixture=trusted_fixture)):
        raise ValueError("Stream occurrence inventory mismatch")
    return True
