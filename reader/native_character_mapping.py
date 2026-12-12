"""Read-only product declared Unicode evidence over normalized stream operands.

Fixed-width only; declared Unicode is not a verified physical glyph identity.
The worker uses the existing bounded native stream transport; no pypdf import.
"""
import base64
import hashlib
import json
import re
import subprocess
import sys
import tempfile

import pymupdf
from reader.character_observation import canonical,MAX_SOURCE_BYTES
from reader.native_character_transport import Unsupported,require
from reader.native_character_streams import _extract as extract_operands,MAX_OUTPUT,TIMEOUT

MAX_CODE_RECORDS=300_000
MAX_FONT_COUNT=1024
MAX_CMAP_TOTAL=8*1024*1024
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



def _name(doc,xref,key):
    kind,value=doc.xref_get_key(xref,key)
    require(kind=="name","EXPECTED_NAME:"+key)
    return value


def _xref(value,doc):
    match=re.fullmatch(r"([1-9][0-9]*) 0 R",value)
    require(match is not None,"UNSUPPORTED_OBJECT_REFERENCE")
    xref=int(match[1])
    require(xref<doc.xref_length(),"OBJECT_REFERENCE_RANGE")
    return xref


def _font_mapping(doc,ref):
    require(isinstance(ref,list) and len(ref)==2 and ref[1]==0,"UNSUPPORTED_FONT_REFERENCE")
    xref=ref[0]
    require(type(xref) is int and 0<xref<doc.xref_length(),"FONT_REFERENCE_RANGE")
    require(_name(doc,xref,"Type")=="/Font","NOT_FONT_OBJECT")
    subtype=_name(doc,xref,"Subtype")
    encoding=_name(doc,xref,"Encoding")
    if subtype in ("/Type1","/TrueType"):
        width=1
        require(encoding=="/WinAnsiEncoding","UNSUPPORTED_SIMPLE_ENCODING")
    elif subtype=="/Type0":
        width=2
        require(encoding in ("/Identity-H","/Identity-V"),"UNSUPPORTED_COMPOSITE_ENCODING")
        kind,value=doc.xref_get_key(xref,"DescendantFonts")
        require(kind=="array","UNSUPPORTED_DESCENDANT")
        match=re.fullmatch(r"\[\s*([1-9][0-9]*\s+0\s+R)\s*\]",value)
        require(match is not None,"UNSUPPORTED_DESCENDANT")
        child=_xref(" ".join(match[1].split()),doc)
        require(_name(doc,child,"Subtype") in ("/CIDFontType0","/CIDFontType2"),"UNSUPPORTED_DESCENDANT")
    else:
        raise Unsupported("UNSUPPORTED_FONT_SUBTYPE")
    kind,value=doc.xref_get_key(xref,"ToUnicode")
    if kind!="null":
        require(kind=="xref","UNSUPPORTED_CMAP_REFERENCE")
        cmap_ref=_xref(value,doc)
        require(doc.xref_is_stream(cmap_ref),"UNSUPPORTED_CMAP_REFERENCE")
        data=doc.xref_stream(cmap_ref)
        table=parse_cmap(data,width)
        evidence={"xref":cmap_ref,"generation":0,"sha256":hashlib.sha256(data).hexdigest(),
                  "decoded_b64":base64.b64encode(data).decode("ascii")}
        return width,table,"EXPLICIT_TOUNICODE",evidence,len(data)
    require(width==1,"MISSING_COMPOSITE_CMAP")
    table={}
    for i in list(range(32,127))+list(range(128,160))+list(range(161,256)):
        if i==173:
            continue
        try:
            table[bytes([i])]=bytes([i]).decode("cp1252",errors="strict")
        except UnicodeDecodeError:
            pass
    return width,table,"WINANSI_SUBSET",None,0


def _rejected(data,page,reason,transport=None):
    return {"schema_version":"1.0","engine_version":pymupdf.VersionBind,
            "source_sha256":hashlib.sha256(data).hexdigest(),"page":page,
            "status":"UNSUPPORTED","reason":reason,"mapping_status":"NOT_EVALUATED",
            "transport":transport,"fonts":[],"operands":[],"native_correspondence":"NOT_EVALUATED"}


def _extract(data,page):
    transport=extract_operands(data,page)
    if transport["status"]!="CONDITIONAL_MATCH":
        return _rejected(data,page,"OPERAND_TRANSPORT_UNSUPPORTED",transport)
    result=_rejected(data,page,None,transport)
    fonts={}
    operands=[]
    total_codes=total_cmap=0
    try:
        with pymupdf.open(stream=data,filetype="pdf") as doc:
            for i,row in enumerate(transport["rows"]):
                key=tuple(row["font"])
                if key not in fonts:
                    require(len(fonts)<MAX_FONT_COUNT,"FONT_LIMIT")
                    try:
                        width,table,method,cmap,nbytes=_font_mapping(doc,row["font"])
                        total_cmap+=nbytes
                        require(total_cmap<=MAX_CMAP_TOTAL,"TOTAL_CMAP_LIMIT")
                        fonts[key]=({"font":list(key),"status":"SUPPORTED","reason":None,
                                     "code_width":width,"mapping_method":method,"cmap":cmap},table)
                    except Unsupported as exc:
                        if str(exc)=="TOTAL_CMAP_LIMIT":
                            raise
                        fonts[key]=({"font":list(key),"status":"UNSUPPORTED","reason":str(exc),
                                     "code_width":None,"mapping_method":None,"cmap":None},None)
                evidence,table=fonts[key]
                raw=bytes.fromhex(row["string_hex"])
                require(len(raw)==row["byte_count"],"TRANSPORT_BYTE_COUNT")
                record={"transport_row":i,"font":list(key),"string_hex":row["string_hex"],
                        "byte_count":len(raw),"status":"UNSUPPORTED","reason":evidence["reason"],
                        "codes":[]}
                if table is not None:
                    width=evidence["code_width"]
                    if len(raw)%width:
                        record["reason"]="INCOMPLETE_SOURCE_CODE"
                    else:
                        total_codes+=len(raw)//width
                        require(total_codes<=MAX_CODE_RECORDS,"CODE_RECORD_LIMIT")
                        for offset in range(0,len(raw),width):
                            code=raw[offset:offset+width]
                            value=table.get(code)
                            record["codes"].append({"byte_offset":offset,
                                "source_code_hex":code.hex().upper(),
                                "status":"MAPPED" if value is not None else "UNKNOWN",
                                "unicode_codepoints":None if value is None else list(map(ord,value))})
                        record["status"]=("UNKNOWN" if any(c["status"]=="UNKNOWN" for c in record["codes"])
                                          else "MAPPED" if record["codes"] else "NOT_APPLICABLE")
                        record["reason"]=None
                operands.append(record)
        statuses={o["status"] for o in operands}
        mapping=("UNSUPPORTED" if "UNSUPPORTED" in statuses else "UNKNOWN" if "UNKNOWN" in statuses
                 else "MAPPED" if "MAPPED" in statuses else "NOT_APPLICABLE")
        result.update(status="OBSERVED",mapping_status=mapping,fonts=[x[0] for x in fonts.values()],
                      operands=operands)
    except Unsupported as exc:
        result["reason"]=str(exc)
    except Exception:
        result["reason"]="NATIVE_MAPPING_EXCEPTION"
    return result


def capture_mapping(data,page):
    if not isinstance(data,bytes) or type(page) is not int or page<1:
        raise ValueError("Invalid input")
    if not 0<len(data)<=MAX_SOURCE_BYTES or not data.startswith(b"%PDF-"):
        return _rejected(data,page,"SOURCE_LIMIT")
    if sys.platform!="linux" or pymupdf.VersionBind!="1.26.7":
        return _rejected(data,page,"UNSUPPORTED_PLATFORM_OR_ENGINE")
    try:
        with tempfile.TemporaryFile() as output:
            worker=subprocess.run([sys.executable,"-I","-m","reader.native_character_mapping",str(page)],
                                  input=data,stdout=output,stderr=subprocess.DEVNULL,timeout=TIMEOUT,check=False)
            if worker.returncode:
                return _rejected(data,page,"WORKER_FAILED")
            output.seek(0)
            encoded=output.read(MAX_OUTPUT+1)
        if len(encoded)>MAX_OUTPUT:
            return _rejected(data,page,"WORKER_OUTPUT_LIMIT")
        r=json.loads(encoded)
        if (not isinstance(r,dict) or r.get("source_sha256")!=hashlib.sha256(data).hexdigest()
                or r.get("page")!=page or r.get("schema_version")!="1.0"
                or r.get("engine_version")!=pymupdf.VersionBind
                or r.get("status") not in ("OBSERVED","UNSUPPORTED")
                or r.get("mapping_status") not in ("MAPPED","UNKNOWN","UNSUPPORTED","NOT_APPLICABLE","NOT_EVALUATED")
                or any(not isinstance(r.get(k),list) for k in ("fonts","operands"))
                or (r["status"]=="UNSUPPORTED" and (r["fonts"] or r["operands"]))):
            return _rejected(data,page,"INVALID_WORKER_RESPONSE")
        return r
    except subprocess.TimeoutExpired:
        return _rejected(data,page,"WORKER_TIMEOUT")
    except (OSError,ValueError,UnicodeError):
        return _rejected(data,page,"WORKER_FAILED")


def verify(record,data,page):
    if canonical(record)!=canonical(capture_mapping(data,page)):
        raise ValueError("Declared mapping evidence mismatch")
    return True


def _worker():
    import resource
    resource.setrlimit(resource.RLIMIT_AS,(1024*1024*1024,1024*1024*1024))
    resource.setrlimit(resource.RLIMIT_CPU,(10,10))
    resource.setrlimit(resource.RLIMIT_FSIZE,(MAX_OUTPUT,MAX_OUTPUT))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    data=sys.stdin.buffer.read(MAX_SOURCE_BYTES+1)
    if len(data)>MAX_SOURCE_BYTES:
        raise ValueError("Source limit")
    sys.stdout.write(canonical(_extract(data,int(sys.argv[1]))))


if __name__=="__main__":
    _worker()
