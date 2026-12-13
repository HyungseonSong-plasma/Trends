"""Trusted-fixture-only source code occurrence inventory; not a runtime parser."""
import base64
import hashlib
from io import BytesIO

from pypdf import PdfReader
from pypdf.generic import ContentStream, IndirectObject, TextStringObject, ByteStringObject
from document.evidence import canonical


class Unsupported(ValueError):
    pass


def require(condition,reason):
    if not condition:
        raise Unsupported(reason)


def string_bytes(value):
    if isinstance(value,ByteStringObject):
        return bytes(value)
    if isinstance(value,TextStringObject):
        try:
            return value.original_bytes
        except (AttributeError,ValueError,TypeError) as exc:
            raise Unsupported("ORIGINAL_STRING_BYTES_UNAVAILABLE") from exc
    raise Unsupported("NON_STRING_TEXT_OPERAND")


# Exact operand arities; no geometry or reading-order inference.
ARITY={b"BT":0,b"ET":0,b"Tf":2,b"Tr":1,b"Tm":6,b"Td":2,b"TD":2,
       b"T*":0,b"TL":1,b"Tc":1,b"Tw":1,b"Tz":1,b"Ts":1,
       b"Tj":1,b"TJ":1,b"'":1,b'"':3}
SHOW={b"Tj",b"TJ",b"'",b'"'}


def inventory(data,page_number,*,trusted_fixture=False):
    if trusted_fixture is not True:
        raise ValueError("Historical parser is restricted to explicitly trusted fixtures")
    if not isinstance(data,bytes):
        raise TypeError("Immutable PDF bytes required")
    if type(page_number) is not int or page_number<1:
        raise ValueError("Invalid page number")
    record={"source_sha256":hashlib.sha256(data).hexdigest(),"page":page_number,
            "status":"UNSUPPORTED","reason":None,"stream":None,"occurrences":[]}
    try:
        reader=PdfReader(BytesIO(data),strict=True)
        require(not reader.is_encrypted,"ENCRYPTED")
        require(page_number<=len(reader.pages),"PAGE_OUT_OF_RANGE")
        page=reader.pages[page_number-1]
        require("/Contents" in page,"NO_CONTENT_STREAM")
        ref=page.raw_get("/Contents")
        require(isinstance(ref,IndirectObject),"CONTENT_STREAM_ARRAY_OR_DIRECT")
        stream=ref.get_object()
        require(hasattr(stream,"get_data"),"CONTENT_NOT_STREAM")
        decoded=stream.get_data()
        record["stream"]={"xref":ref.idnum,"generation":ref.generation,
                          "decoded_sha256":hashlib.sha256(decoded).hexdigest(),
                          "decoded_b64":base64.b64encode(decoded).decode("ascii")}
        resources=page.get("/Resources")
        require(resources is not None,"MISSING_RESOURCES")
        fonts=resources.get_object().get("/Font")
        require(fonts is not None,"MISSING_FONT_RESOURCES")
        fonts=fonts.get_object()
        active=False
        font=None
        mode=0
        rows=[]
        for oi,(operands,op) in enumerate(ContentStream(stream,reader).operations):
            require(op in ARITY,"UNSUPPORTED_OPERATOR:"+op.decode("ascii","replace"))
            require(len(operands)==ARITY[op],"INVALID_OPERAND_COUNT")
            if op==b"BT":
                require(not active,"NESTED_TEXT_OBJECT")
                active=True
                continue
            if op==b"ET":
                require(active,"UNBALANCED_ET")
                active=False
                continue
            require(active,"OPERATOR_OUTSIDE_TEXT_OBJECT")
            if op==b"Tf":
                name=operands[0]
                require(name in fonts,"UNKNOWN_FONT_RESOURCE")
                obj=fonts[name].get_object()
                require(obj.get("/Subtype")=="/Type1","UNSUPPORTED_FONT_SUBTYPE")
                font=str(name)
            elif op==b"Tr":
                value=operands[0]
                require(type(value).__name__=="NumberObject" and 0<=value<=7,"INVALID_RENDER_MODE")
                mode=int(value)
            elif op in SHOW:
                require(font is not None,"MISSING_ACTIVE_FONT")
                if op==b"TJ":
                    from pypdf.generic import ArrayObject, NumberObject, FloatObject
                    require(isinstance(operands[0],ArrayObject),"INVALID_TJ_ARRAY")
                    strings=[]
                    for ai,value in enumerate(operands[0]):
                        if isinstance(value,(NumberObject,FloatObject)):
                            continue
                        strings.append((ai,string_bytes(value)))
                else:
                    pos=2 if op==b'"' else 0
                    strings=[(pos,string_bytes(operands[pos]))]
                for operand_index,raw in strings:
                    for offset,code in enumerate(raw):
                        rows.append({"operator_index":oi,"operator":op.decode("ascii"),
                                     "operand_index":operand_index,"byte_offset":offset,
                                     "font_resource":font,"render_mode":mode,"source_code":code})
        require(not active,"UNCLOSED_TEXT_OBJECT")
        record.update(status="PASS",reason=None,occurrences=rows)
    except Unsupported as exc:
        record["reason"]=str(exc)
    return record


def verify(record,data,page_number,*,trusted_fixture=False):
    if canonical(record)!=canonical(inventory(data,page_number,trusted_fixture=trusted_fixture)):
        raise ValueError("Source occurrence inventory mismatch")
    return True
