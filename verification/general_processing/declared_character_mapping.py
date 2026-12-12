"""Bounded declared PDF Unicode mapping, trusted fixture audit only.

No universal CMap interpreter, no fallback from glyph IDs, no product use.
The accepted CMap grammar is intentionally narrow and fails closed.
"""
from io import BytesIO
import hashlib
import base64
import re
import json

from pypdf import PdfReader
from pypdf.generic import ContentStream, IndirectObject, NameObject, StreamObject
from .source_character_inventory import inventory, string_bytes, Unsupported, require
from .character_observation import capture, serialize
from .character_occurrence_audit import codepoints
from document.evidence import canonical

# Standard fixture prologue/epilogue only, no executable PostScript or usecmap.
HEADER=re.compile(rb"/CIDInit /ProcSet findresource begin\s+12 dict begin\s+begincmap\s+/CIDSystemInfo << /Registry \(Adobe\) /Ordering \(UCS\) /Supplement 0 >> def\s+/CMapName /[A-Za-z0-9_-]+ def\s+/CMapType 2 def\s+")
TAIL=re.compile(rb"endcmap\s+CMapName currentdict /CMap defineresource pop\s+end\s+end\s*")
HEX=rb"<([0-9A-Fa-f]+)>"
BLOCK=re.compile(rb"([0-9]+)\s+begin(bfchar|bfrange)\s+(.*?)\s+end\2\s*",re.S)
LIMIT=4096


def parse_cmap(data,width):
    require(width in (1,2),"UNSUPPORTED_CODE_WIDTH")
    require(isinstance(data,bytes) and len(data)<=262144,"CMAP_SIZE")
    head=HEADER.match(data)
    require(head is not None,"UNSUPPORTED_CMAP_HEADER")
    domain=b"FF"*width
    space=re.match(rb"1\s+begincodespacerange\s+<"+b"00"*width+rb">\s+<"+domain+rb">\s+endcodespacerange\s*",data[head.end():],re.I)
    require(space is not None,"UNSUPPORTED_CODESPACE")
    pos=head.end()+space.end()
    result={}
    def src(value):
        require(len(value)==2*width,"INVALID_SOURCE_WIDTH")
        return bytes.fromhex(value.decode("ascii"))
    def dst(value):
        require(len(value)%4==0 and 0<len(value)<=128,"INVALID_UTF16")
        try:
            return bytes.fromhex(value.decode("ascii")).decode("utf-16-be",errors="strict")
        except (ValueError,UnicodeError) as exc:
            raise Unsupported("INVALID_UTF16") from exc
    def put(code,value):
        require(code not in result,"DUPLICATE_CMAP_SOURCE")
        require(len(result)<LIMIT,"CMAP_ENTRY_LIMIT")
        result[code]=value
    while not TAIL.fullmatch(data[pos:]):
        block=BLOCK.match(data,pos)
        require(block is not None,"UNSUPPORTED_CMAP_BLOCK")
        count=int(block[1])
        require(0<count<=LIMIT,"INVALID_BLOCK_COUNT")
        lines=block[3].splitlines()
        lines=[line.strip() for line in lines if line.strip()]
        require(len(lines)==count,"CMAP_BLOCK_COUNT_MISMATCH")
        for line in lines:
            if block[2]==b"bfchar":
                m=re.fullmatch(HEX+rb"\s+"+HEX,line)
                require(m is not None,"INVALID_BFCHAR")
                put(src(m[1]),dst(m[2]))
            else:
                m=re.fullmatch(HEX+rb"\s+"+HEX+rb"\s+(.+)",line)
                require(m is not None,"INVALID_BFRANGE")
                a,b=int.from_bytes(src(m[1]),"big"),int.from_bytes(src(m[2]),"big")
                require(a<=b and b-a+1<=LIMIT-len(result),"INVALID_CMAP_RANGE")
                n=b-a+1
                scalar=re.fullmatch(HEX,m[3])
                if scalar:
                    raw=scalar[1]
                    require(len(raw)%4==0 and 0<len(raw)<=128,"INVALID_UTF16")
                    base=int(raw,16)
                    require(base+n-1 < 1<<(4*len(raw)),"CMAP_RANGE_OVERFLOW")
                    values=[f"{base+i:0{len(raw)}X}".encode() for i in range(n)]
                else:
                    array=re.fullmatch(rb"\[\s*((?:<[^>]*>\s*)+)\]",m[3])
                    require(array is not None,"INVALID_BFRANGE_ARRAY")
                    values=re.findall(HEX,array[1])
                    require(re.fullmatch(rb"(?:<[0-9A-Fa-f]+>\s*)+",array[1]) is not None and len(values)==n,"CMAP_RANGE_LENGTH")
                for i,value in enumerate(values):
                    put((a+i).to_bytes(width,"big"),dst(value))
        pos=block.end()
    require(bool(result),"EMPTY_CMAP")
    return result


def font_mapping(font):
    subtype=font.get("/Subtype")
    if subtype=="/Type1":
        width=1
        require(font.get("/Encoding")=="/WinAnsiEncoding","UNSUPPORTED_SIMPLE_ENCODING")
    elif subtype=="/Type0":
        width=2
        require(font.get("/Encoding")=="/Identity-H","UNSUPPORTED_COMPOSITE_ENCODING")
        descendants=font["/DescendantFonts"]
        require(len(descendants)==1 and descendants[0].get_object().get("/Subtype")=="/CIDFontType2","UNSUPPORTED_DESCENDANT")
        require("/ToUnicode" in font,"MISSING_COMPOSITE_CMAP")
    else:
        raise Unsupported("UNSUPPORTED_FONT_SUBTYPE")
    if "/ToUnicode" in font:
        cmap=font["/ToUnicode"]
        require(isinstance(cmap,StreamObject),"UNSUPPORTED_CMAP_REFERENCE")
        return width,parse_cmap(cmap.get_data(),width),"EXPLICIT_TOUNICODE"
    # Conservative unambiguous subset; no undefined WinAnsi codes or soft hyphen/NBSP.
    table={}
    for i in list(range(32,127))+list(range(128,160))+list(range(161,256)):
        if i==173:
            continue
        try:
            table[bytes([i])]=bytes([i]).decode("cp1252",errors="strict")
        except UnicodeDecodeError:
            pass
    return width,table,"WINANSI_SUBSET"


def composite_rows(page,reader):
    # Limited Type0 bridge, reuses ContentStream and source byte decoder.
    # General source inventory remains Type1-only, not silently broadened.
    ref=page.raw_get("/Contents")
    require(isinstance(ref,IndirectObject),"UNSUPPORTED_CONTENT")
    stream=ref.get_object()
    require(isinstance(stream,StreamObject),"UNSUPPORTED_CONTENT")
    ops=ContentStream(stream,reader).operations
    require([op for _,op in ops]==[b"BT",b"Tf",b"Tm",b"Tj",b"ET"],"UNSUPPORTED_COMPOSITE_OPERATOR_SEQUENCE")
    require([len(args) for args,_ in ops]==[0,2,6,1,0],"INVALID_COMPOSITE_OPERANDS")
    font=str(ops[1][0][0])
    raw=string_bytes(ops[3][0][0])
    require(len(raw)%2==0,"INCOMPLETE_COMPOSITE_CODE")
    return [{"operator_index":3,"operand_index":0,"byte_offset":i,
             "font_resource":font,"source_code_hex":raw[i:i+2].hex().upper()} for i in range(0,len(raw),2)]


def audit(data,page_number,*,trusted_fixture=False):
    if trusted_fixture is not True:
        raise ValueError("Trusted authored fixtures required")
    if not isinstance(data,bytes) or type(page_number) is not int or page_number<1:
        raise ValueError("Invalid input")
    out={"source_sha256":hashlib.sha256(data).hexdigest(),"page":page_number,
         "status":"UNSUPPORTED","reason":None,"rows":[],"stream":None,"observation":None}
    try:
        reader=PdfReader(BytesIO(data),strict=True)
        require(not reader.is_encrypted and page_number<=len(reader.pages),"UNSUPPORTED_DOCUMENT")
        page=reader.pages[page_number-1]
        ref=page.raw_get("/Contents")
        require(isinstance(ref,IndirectObject) and isinstance(ref.get_object(),StreamObject),"UNSUPPORTED_CONTENT")
        decoded=ref.get_object().get_data()
        out["stream"]={"xref":ref.idnum,"generation":ref.generation,
                       "decoded_sha256":hashlib.sha256(decoded).hexdigest(),
                       "decoded_b64":base64.b64encode(decoded).decode("ascii")}
        fonts=page["/Resources"]["/Font"]
        require(len(fonts)==1,"MULTIPLE_FONT_RESOURCES")
        name=next(iter(fonts))
        font=fonts[name]
        if font.get("/Subtype")=="/Type0":
            rows=composite_rows(page,reader)
        else:
            native=inventory(data,page_number,trusted_fixture=True)
            require(native["status"]=="PASS",native["reason"])
            rows=[{"operator_index":r["operator_index"],"operand_index":r["operand_index"],
                   "byte_offset":r["byte_offset"],"font_resource":r["font_resource"],
                   "source_code_hex":f'{r["source_code"]:02X}'} for r in native["occurrences"]]
        out["rows"]=rows
        require(bool(rows),"NO_SOURCE_CODES")
        width,table,method=font_mapping(font)
        for row in rows:
            code=bytes.fromhex(row["source_code_hex"])
            require(len(code)==width and row["font_resource"]==str(name),"SOURCE_FONT_OR_WIDTH_MISMATCH")
            value=table.get(code)
            row.update(mapping_method=method,mapping_status="MAPPED" if value is not None else "UNKNOWN",
                       unicode_codepoints=None if value is None else [ord(c) for c in value])
        out["status"]="MAPPED" if all(r["mapping_status"]=="MAPPED" for r in rows) else "UNKNOWN"
    except Unsupported as exc:
        out["reason"]=str(exc)
        for row in out["rows"]:
            row.update(mapping_method=None,mapping_status="UNSUPPORTED",unicode_codepoints=None)
    # Native evidence kept independent. Not a per-occurrence match.
    obs=capture(data,page_number)
    out["observation"]=json.loads(serialize(obs))
    out["native_codepoints"]=[r.codepoint for r in obs.trace_refs]
    out["native_correspondence"]="NOT_EVALUATED"
    expected=([cp for row in out["rows"] for cp in row["unicode_codepoints"]]
              if out["status"]=="MAPPED" else None)
    channels={"rawdict":codepoints(json.loads(obs.rawdict_json),True),
              "strict_rawdict":codepoints(json.loads(obs.strict_rawdict_json),True),
              "texttrace":out["native_codepoints"]}
    out["channel_sequence_comparison"]={name:{"observed":values,
        "status":"NOT_EVALUATED" if expected is None else "PASS" if values==expected else "FAIL"}
        for name,values in channels.items()}
    return out


def verify(record,data,page_number,*,trusted_fixture=False):
    if canonical(record)!=canonical(audit(data,page_number,trusted_fixture=trusted_fixture)):
        raise ValueError("Mapping evidence mismatch")
    return True
