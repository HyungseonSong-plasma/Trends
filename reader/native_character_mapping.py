"""Read-only product declared Unicode evidence over normalized stream operands.

Fixed-width and explicit bounded mixed-width CMaps; declared Unicode is not a verified physical glyph identity.
The worker uses the existing bounded native stream transport; no pypdf import.
"""
import base64
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from reader.native_worker_limits import supported_platform,install_limits,write_record

import pymupdf
from reader.character_observation import canonical,MAX_SOURCE_BYTES
from reader.native_character_transport import Unsupported,require
from reader.native_character_streams import _extract as extract_operands,MAX_OUTPUT,TIMEOUT

MAX_CODE_RECORDS=300_000
MAX_FONT_COUNT=1024
MAX_CMAP_TOTAL=8*1024*1024
# Standard fixture prologue/epilogue only, no executable PostScript or usecmap.
HEADER=re.compile(rb"/CIDInit\s+/ProcSet\s+findresource\s+begin\s+[0-9]{1,3}\s+dict\s+begin\s+begincmap\s+/CIDSystemInfo\s*<<\s*/Registry\s*\(Adobe\)\s*/Ordering\s*\(UCS\)\s*/Supplement\s+[0-9]{1,6}\s*>>\s*def\s+/CMapName\s*/[A-Za-z0-9_.+-]+\s+def\s+/CMapType\s+2\s+def\s+(?:/WMode\s+[01]\s+def\s+)?")
TAIL=re.compile(rb"endcmap\s+CMapName currentdict /CMap defineresource pop\s+end\s+end\s*")
HEX=rb"<([0-9A-Fa-f]+)>"
BLOCK=re.compile(rb"([0-9]+)\s+begin(bfchar|bfrange)\s+(.*?)\s+end\2\s*",re.S)
LIMIT=4096


# An explicit encoding CMap, not arbitrary PostScript. The ROS dictionary
# is deliberately restricted to literal names and a nonnegative supplement.
ENC_HEADER=re.compile(rb"/CIDInit /ProcSet findresource begin\s+12 dict begin\s+begincmap\s+/CIDSystemInfo << /Registry \([A-Za-z0-9_-]+\) /Ordering \([A-Za-z0-9_-]+\) /Supplement [0-9]{1,6} >> def\s+/CMapName /[A-Za-z0-9_-]+ def\s+/CMapType 1 def\s+")
SPACE=re.compile(rb"([0-9]{1,3})\s+begincodespacerange\s+(.*?)\s+endcodespacerange\s*",re.S)
CID_BLOCK=re.compile(rb"([0-9]{1,4})\s+begin(cidchar|cidrange)\s+(.*?)\s+end\2\s*",re.S)


def _hex_code(value):
    require(len(value) in (2,4,6,8),"INVALID_SOURCE_WIDTH")
    return bytes.fromhex(value.decode("ascii"))


def _rectangle(lo,hi):
    # Accept contiguous rectangular byte ranges only: after first differing
    # byte, all remaining lower/upper bytes must be 00/FF.
    require(len(lo)==len(hi) and lo<=hi,"INVALID_CODESPACE")
    diff=next((i for i,(a,b) in enumerate(zip(lo,hi)) if a!=b),len(lo))
    require(all(x==0 for x in lo[diff+1:]) and all(x==255 for x in hi[diff+1:]),
            "NONRECTANGULAR_CODESPACE")


def _spaces(data,pos):
    block=SPACE.match(data,pos)
    require(block is not None,"UNSUPPORTED_CODESPACE")
    n=int(block[1])
    pairs=re.findall(HEX+rb"\s+"+HEX,block[2])
    require(0<n<=64 and len(pairs)==n and
            re.fullmatch(rb"(?:\s*"+HEX+rb"\s+"+HEX+rb"\s*)+",block[2]) is not None,
            "INVALID_CODESPACE_COUNT")
    ranges=sorted((_hex_code(a),_hex_code(b)) for a,b in pairs)
    for a,b in ranges:
        _rectangle(a,b)
    for i,(a,b) in enumerate(ranges):
        for c,d in ranges[i+1:]:
            n=min(len(a),len(c))
            require(b[:n]<c[:n] or d[:n]<a[:n],"AMBIGUOUS_CODESPACE")
    return tuple(ranges),block.end()


def _inside(code,spaces):
    return any(len(code)==len(a) and a<=code<=b for a,b in spaces)


def _encoding(data):
    require(isinstance(data,bytes) and len(data)<=262144,"CMAP_SIZE")
    head=ENC_HEADER.match(data)
    require(head is not None,"UNSUPPORTED_ENCODING_HEADER")
    spaces,pos=_spaces(data,head.end())
    table={}
    while not TAIL.fullmatch(data[pos:]):
        block=CID_BLOCK.match(data,pos)
        require(block is not None,"UNSUPPORTED_ENCODING_BLOCK")
        count=int(block[1])
        lines=[line.strip() for line in block[3].splitlines() if line.strip()]
        require(0<count<=LIMIT and len(lines)==count,"ENCODING_BLOCK_COUNT")
        for line in lines:
            if block[2]==b"cidchar":
                match=re.fullmatch(HEX+rb"\s+([0-9]{1,5})",line)
                require(match is not None,"INVALID_CIDCHAR")
                lo=hi=_hex_code(match[1])
                cid=int(match[2])
            else:
                match=re.fullmatch(HEX+rb"\s+"+HEX+rb"\s+([0-9]{1,5})",line)
                require(match is not None,"INVALID_CIDRANGE")
                lo,hi=_hex_code(match[1]),_hex_code(match[2])
                cid=int(match[3])
            require(len(lo)==len(hi) and lo<=hi,"INVALID_CIDRANGE")
            first,last=int.from_bytes(lo,"big"),int.from_bytes(hi,"big")
            require(last-first+1<=LIMIT-len(table) and cid+last-first<=65535,"CID_RANGE_LIMIT")
            for i,code in enumerate(range(first,last+1)):
                raw=code.to_bytes(len(lo),"big")
                require(_inside(raw,spaces) and raw not in table,"INVALID_OR_DUPLICATE_ENCODING_CODE")
                table[raw]=cid+i
        pos=block.end()
    require(bool(table),"EMPTY_ENCODING")
    return spaces,table


def parse_cmap(data,width,*,expected_spaces=None,simple_subset=False):
    require(width in (1,2) or (width is None and expected_spaces is not None),"UNSUPPORTED_CODE_WIDTH")
    require(isinstance(data,bytes) and len(data)<=262144,"CMAP_SIZE")
    # Remove comments only from the supported declarative grammar; it has no
    # arbitrary literal strings other than the fixed Adobe/UCS prologue.
    data=re.sub(rb"%[^\r\n]*",b"",data).strip()+b"\n"
    head=HEADER.match(data)
    require(head is not None,"UNSUPPORTED_CMAP_HEADER")
    spaces,pos=_spaces(data,head.end())
    if expected_spaces is None:
        if simple_subset:
            require(width==1 and all(len(lo)==1 for lo,hi in spaces),"UNSUPPORTED_CODESPACE")
        else:
            require(spaces==((b"\x00"*width,b"\xff"*width),),"UNSUPPORTED_CODESPACE")
    else:
        require(spaces==expected_spaces,"CODESPACE_DISAGREEMENT")
    result={}
    def src(value):
        code=_hex_code(value)
        require(_inside(code,spaces),"SOURCE_OUTSIDE_CODESPACE")
        return code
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
        # Entries are token sequences, not physical lines. Never use line
        # breaks as a semantic separator in declarative CMap blocks.
        entry=(HEX+rb"\s+"+HEX if block[2]==b"bfchar" else
               HEX+rb"\s+"+HEX+rb"\s+(?:<[^>]*>|\[\s*(?:<[^>]*>\s*)+\])")
        pattern=re.compile(entry)
        body=block[3]
        lines=[]
        pos2=0
        while pos2<len(body):
            ws=re.match(rb"\s*",body[pos2:])
            pos2+=ws.end()
            if pos2==len(body):
                break
            match=pattern.match(body,pos2)
            require(match is not None,"INVALID_CMAP_ENTRY")
            lines.append(re.sub(rb"\s+",b" ",match.group()))
            require(len(lines)<=count,"CMAP_BLOCK_COUNT_MISMATCH")
            pos2=match.end()
        require(len(lines)==count,"CMAP_BLOCK_COUNT_MISMATCH")
        for line in lines:
            if block[2]==b"bfchar":
                m=re.fullmatch(HEX+rb"\s+"+HEX,line)
                require(m is not None,"INVALID_BFCHAR")
                put(src(m[1]),dst(m[2]))
            else:
                m=re.fullmatch(HEX+rb"\s+"+HEX+rb"\s+(.+)",line)
                require(m is not None,"INVALID_BFRANGE")
                lo,hi=src(m[1]),src(m[2])
                require(len(lo)==len(hi),"INVALID_RANGE_WIDTH")
                a,b=int.from_bytes(lo,"big"),int.from_bytes(hi,"big")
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
                    code=(a+i).to_bytes(len(lo),"big")
                    require(_inside(code,spaces),"SOURCE_OUTSIDE_CODESPACE")
                    put(code,dst(value))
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
    encoding_kind,encoding=doc.xref_get_key(xref,"Encoding")
    enc_evidence=None
    enc_table=None
    spaces=None
    enc_bytes=0
    if subtype in ("/Type1","/MMType1","/TrueType","/Type3"):
        # PDF simple-font codes are one byte regardless of Encoding.
        # ToUnicode maps those original codes, not the glyph names or CIDs.
        width=1
    elif subtype=="/Type0":
        width=2
        if encoding_kind=="xref":
            enc_ref=_xref(encoding,doc)
            require(doc.xref_is_stream(enc_ref),"UNSUPPORTED_ENCODING_REFERENCE")
            enc_data=doc.xref_stream(enc_ref)
            spaces,enc_table=_encoding(enc_data)
            width=None
            enc_bytes=len(enc_data)
            enc_evidence={"xref":enc_ref,"generation":0,"sha256":hashlib.sha256(enc_data).hexdigest(),
                          "decoded_b64":base64.b64encode(enc_data).decode("ascii"),
                          "codespaces":[[lo.hex().upper(),hi.hex().upper()] for lo,hi in spaces]}
        else:
            require(encoding_kind=="name" and encoding in ("/Identity-H","/Identity-V"),"UNSUPPORTED_COMPOSITE_ENCODING")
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
        table=parse_cmap(data,width,expected_spaces=spaces,simple_subset=(width==1))
        evidence={"xref":cmap_ref,"generation":0,"sha256":hashlib.sha256(data).hexdigest(),
                  "decoded_b64":base64.b64encode(data).decode("ascii")}
        if enc_table is not None:
            require(set(table)<=set(enc_table),"TOUNICODE_CODE_NOT_IN_ENCODING")
            evidence["encoding"]=enc_evidence
        return width,table,"EXPLICIT_TOUNICODE",evidence,len(data)+enc_bytes,enc_table,spaces
    require(width==1,"MISSING_COMPOSITE_CMAP")
    table=_simple_encoding(doc,xref,encoding_kind,encoding)
    return width,table,("WINANSI_SUBSET" if encoding_kind=="name" and
                       encoding=="/WinAnsiEncoding" else "DECLARED_ENCODING_SUBSET"),None,0,None,None


def _winansi_subset():
    table={}
    for i in list(range(32,127))+list(range(128,160))+list(range(161,256)):
        if i==173:
            continue
        try:
            table[bytes([i])]=bytes([i]).decode("cp1252",errors="strict")
        except UnicodeDecodeError:
            pass
    return table


def _simple_encoding(doc,xref,kind,value):
    if kind=="name" and value=="/WinAnsiEncoding":
        return _winansi_subset()
    # Do not guess the built-in encoding of embedded or symbolic fonts.
    # Resolve explicit Encoding dictionaries with typed native objects.
    require(kind in ("dict","xref"),"UNSUPPORTED_SIMPLE_ENCODING")
    m=pymupdf.mupdf
    pdf=m.pdf_document_from_fz_document(doc.this)
    obj=m.pdf_load_object(pdf,xref)
    enc=m.pdf_dict_gets(obj,"Encoding")
    require(m.pdf_is_dict(enc),"UNSUPPORTED_SIMPLE_ENCODING")
    base=m.pdf_dict_gets(enc,"BaseEncoding")
    if m.pdf_is_name(base) and m.pdf_to_name(base)=="WinAnsiEncoding":
        table=_winansi_subset()
    else:
        # Unqualified base encodings are intentionally not synthesized.
        table={}
    dif=m.pdf_dict_gets(enc,"Differences")
    require(m.pdf_is_array(dif),"UNSUPPORTED_SIMPLE_ENCODING")
    count=m.pdf_array_len(dif)
    require(0<count<=512,"INVALID_DIFFERENCES_COUNT")
    code=None
    seen=set()
    for i in range(count):
        item=m.pdf_array_get(dif,i)
        if m.pdf_is_int(item):
            code=m.pdf_to_int(item)
            require(0<=code<=255,"INVALID_DIFFERENCES_CODE")
        elif m.pdf_is_name(item):
            require(code is not None and 0<=code<=255 and code not in seen,
                    "INVALID_OR_DUPLICATE_DIFFERENCES_CODE")
            name=m.pdf_to_name(item)
            # Strict AGL lookup; no CID/GID fallback or uniXXXX guessing.
            cp=m.fz_unicode_from_glyph_name_strict(name)
            require(type(cp) is int and 0<cp<=0x10ffff and not 0xd800<=cp<=0xdfff,
                    "UNKNOWN_DECLARED_GLYPH_NAME")
            table[bytes([code])]=chr(cp)
            seen.add(code)
            code+=1
        else:
            raise Unsupported("INVALID_DIFFERENCES_OPERAND")
    require(bool(seen),"EMPTY_DIFFERENCES")
    return table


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
                        width,table,method,cmap,nbytes,enc_table,spaces=_font_mapping(doc,row["font"])
                        total_cmap+=nbytes
                        require(total_cmap<=MAX_CMAP_TOTAL,"TOTAL_CMAP_LIMIT")
                        fonts[key]=({"font":list(key),"status":"SUPPORTED","reason":None,
                                     "code_width":width,"mapping_method":method,"cmap":cmap},table,enc_table,spaces)
                    except Unsupported as exc:
                        if str(exc)=="TOTAL_CMAP_LIMIT":
                            raise
                        fonts[key]=({"font":list(key),"status":"UNSUPPORTED","reason":str(exc),
                                     "code_width":None,"mapping_method":None,"cmap":None},None,None,None)
                evidence,table,enc_table,spaces=fonts[key]
                raw=bytes.fromhex(row["string_hex"])
                require(len(raw)==row["byte_count"],"TRANSPORT_BYTE_COUNT")
                record={"transport_row":i,"font":list(key),"string_hex":row["string_hex"],
                        "byte_count":len(raw),"status":"UNSUPPORTED","reason":evidence["reason"],
                        "codes":[]}
                if table is not None:
                    width=evidence["code_width"]
                    parts=[]
                    try:
                        if width is not None:
                            require(len(raw)%width==0,"INCOMPLETE_SOURCE_CODE")
                            parts=[(offset,raw[offset:offset+width]) for offset in range(0,len(raw),width)]
                        else:
                            offset=0
                            while offset<len(raw):
                                candidates=[raw[offset:offset+n] for n in (1,2,3,4)
                                    if offset+n<=len(raw) and _inside(raw[offset:offset+n],spaces)]
                                require(len(candidates)==1,"INCOMPLETE_OR_INVALID_SOURCE_CODE")
                                code=candidates[0]
                                require(code in enc_table,"SOURCE_CODE_NOT_IN_ENCODING")
                                parts.append((offset,code))
                                offset+=len(code)
                                require(len(parts)<=MAX_CODE_RECORDS-total_codes,"CODE_RECORD_LIMIT")
                    except Unsupported as exc:
                        if str(exc)=="CODE_RECORD_LIMIT":
                            raise
                        record["reason"]=str(exc)
                    else:
                        total_codes+=len(parts)
                        require(total_codes<=MAX_CODE_RECORDS,"CODE_RECORD_LIMIT")
                        for offset,code in parts:
                            value=table.get(code)
                            item={"byte_offset":offset,
                                "source_code_hex":code.hex().upper(),
                                "status":"MAPPED" if value is not None else "UNKNOWN",
                                "unicode_codepoints":None if value is None else list(map(ord,value))}
                            if enc_table is not None:
                                item["cid"]=enc_table[code]
                            record["codes"].append(item)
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
    if not supported_platform() or pymupdf.VersionBind!="1.26.7":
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
    install_limits(1024*1024*1024,10,MAX_OUTPUT)
    data=sys.stdin.buffer.read(MAX_SOURCE_BYTES+1)
    if len(data)>MAX_SOURCE_BYTES:
        raise ValueError("Source limit")
    write_record(canonical(_extract(data,int(sys.argv[1]))),MAX_OUTPUT)


if __name__=="__main__":
    _worker()
