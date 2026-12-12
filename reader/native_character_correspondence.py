"""Conditional source-to-texttrace correspondence; never physical identity proof."""
import hashlib
import json
import subprocess
import sys
import tempfile

import pymupdf
from reader.character_observation import capture,serialize,canonical,MAX_SOURCE_BYTES
from reader.native_character_mapping import _extract as mapping_extract
from reader.native_character_streams import MAX_OUTPUT,TIMEOUT

MODES={0:(0,),1:(1,),2:(0,1),3:(3,)}
MAX_TRACE_RECORDS=300_000
ASSUMPTION="Ordered source-mode runs and ordered Unicode sequences within each paint channel"


def match_ordered(rows,tokens):
    """Source records contain declared Unicode sequences, not guessed glyphs."""
    if any(r["render_mode"] not in MODES or not r["unicode_codepoints"] or
           any(type(c) is not int or not 0<=c<=0x10ffff or 0xd800<=c<=0xdfff or c==0xfffd
               for c in r["unicode_codepoints"]) for r in rows):
        return None,"UNSUPPORTED_CODE_OR_MODE"
    if len({tuple(t[:2]) for t in tokens})!=len(tokens):
        return None,"DUPLICATE_TRACE_REFERENCE"
    if len({tuple(r["source_ref"]) for r in rows})!=len(rows):
        return None,"DUPLICATE_SOURCE_REFERENCE"
    links=[]
    start=cursor=0
    while start<len(rows):
        mode=rows[start]["render_mode"]
        end=start+1
        while end<len(rows) and rows[end]["render_mode"]==mode:
            end+=1
        kinds=MODES[mode]
        expected=[c for r in rows[start:end] for c in r["unicode_codepoints"]]
        n=len(expected)*len(kinds)
        chunk=tokens[cursor:cursor+n]
        if len(chunk)!=n or any(t[3] not in kinds for t in chunk):
            return None,"PAINT_RUN_MISMATCH"
        channels={k:[t for t in chunk if t[3]==k] for k in kinds}
        if any([t[2] for t in channels[k]]!=expected for k in kinds):
            return None,"CODEPOINT_OR_ORDER_MISMATCH"
        offset=0
        for row in rows[start:end]:
            width=len(row["unicode_codepoints"])
            links.append({"source_ref":row["source_ref"],
                          "source_code_hex":row["source_code_hex"],
                          "unicode_codepoints":row["unicode_codepoints"],
                          "paint_channels":[{"paint_type":k,"trace_refs":[list(t[:2]) for t in channels[k][offset:offset+width]]}
                                            for k in kinds]})
            offset+=width
        cursor+=n
        start=end
    if cursor!=len(tokens):
        return None,"EXTRA_TRACE_RECORDS"
    return links,None


def rejected(data,page,reason):
    return {"schema_version":"1.0","engine_version":pymupdf.VersionBind,
            "source_sha256":hashlib.sha256(data).hexdigest(),"page":page,
            "status":"UNSUPPORTED","reason":reason,"mapping":None,"observation":None,
            "links":[],"unmatched_source_refs":[],"unresolved_operand_refs":[],
            "unmatched_trace_refs":[],"assumption":ASSUMPTION,
            "original_operator_identity":"NOT_EVALUATED",
            "rawdict_correspondence":"NOT_EVALUATED"}


def _extract(data,page):
    out=rejected(data,page,None)
    mapping=mapping_extract(data,page)
    out["mapping"]=mapping
    try:
        obs=capture(data,page)
        if (mapping["source_sha256"]!=out["source_sha256"] or obs.source_sha256!=out["source_sha256"]
            or mapping["page"]!=page or obs.page_number!=page or
            mapping["engine_version"]!=obs.engine_version):
            return rejected(data,page,"SOURCE_IDENTITY_MISMATCH")
        if len(obs.trace_refs)>MAX_TRACE_RECORDS:
            return rejected(data,page,"TRACE_RECORD_LIMIT")
        out["observation"]=json.loads(serialize(obs))
        spans=json.loads(obs.texttrace_json)
        tokens=[(r.span_index,r.char_index,r.codepoint,spans[r.span_index]["type"]) for r in obs.trace_refs]
        out["unmatched_trace_refs"]=[list(t[:2]) for t in tokens]
        transport=mapping["transport"]
        if mapping["status"]!="OBSERVED":
            if transport is not None:
                out["unresolved_operand_refs"]=list(range(len(transport["rows"])))
            out["reason"]="MAPPING_TRANSPORT_UNSUPPORTED"
            return out
        rows=[]
        for operand in mapping["operands"]:
            index=operand["transport_row"]
            if operand["status"]=="UNSUPPORTED":
                out["unresolved_operand_refs"].append(index)
            for code in operand["codes"]:
                ref=[index,code["byte_offset"]]
                out["unmatched_source_refs"].append(ref)
                rows.append({"source_ref":ref,"source_code_hex":code["source_code_hex"],
                             "unicode_codepoints":code["unicode_codepoints"],
                             "render_mode":transport["rows"][index]["render_mode"]})
        if mapping["mapping_status"]=="UNSUPPORTED":
            out["reason"]="UNSUPPORTED_DECLARED_MAPPING"
            return out
        if mapping["mapping_status"]=="UNKNOWN":
            out.update(status="UNKNOWN",reason="UNKNOWN_DECLARED_MAPPING")
            return out
        if not rows and not tokens:
            out.update(status="NOT_APPLICABLE",reason="NO_CHARACTER_RECORDS")
            return out
        links,reason=match_ordered(rows,tokens)
        if links is None:
            out.update(status="UNSUPPORTED" if reason=="UNSUPPORTED_CODE_OR_MODE" else "UNKNOWN",reason=reason)
            return out
        out.update(status="CONDITIONAL_MATCH",reason=None,links=links,
                   unmatched_source_refs=[],unmatched_trace_refs=[])
        return out
    except Exception:
        return rejected(data,page,"OBSERVATION_OR_CORRESPONDENCE_EXCEPTION")


def capture_correspondence(data,page):
    if not isinstance(data,bytes) or type(page) is not int or page<1:
        raise ValueError("Invalid input")
    if not 0<len(data)<=MAX_SOURCE_BYTES or not data.startswith(b"%PDF-"):
        return rejected(data,page,"SOURCE_LIMIT")
    if sys.platform!="linux" or pymupdf.VersionBind!="1.26.7":
        return rejected(data,page,"UNSUPPORTED_PLATFORM_OR_ENGINE")
    try:
        with tempfile.TemporaryFile() as output:
            worker=subprocess.run([sys.executable,"-I","-m","reader.native_character_correspondence",str(page)],
                                  input=data,stdout=output,stderr=subprocess.DEVNULL,timeout=TIMEOUT,check=False)
            if worker.returncode:
                return rejected(data,page,"WORKER_FAILED")
            output.seek(0)
            encoded=output.read(MAX_OUTPUT+1)
        if len(encoded)>MAX_OUTPUT:
            return rejected(data,page,"WORKER_OUTPUT_LIMIT")
        r=json.loads(encoded)
        if (not isinstance(r,dict) or r.get("source_sha256")!=hashlib.sha256(data).hexdigest()
                or r.get("page")!=page or r.get("schema_version")!="1.0"
                or r.get("engine_version")!=pymupdf.VersionBind
                or r.get("status") not in ("CONDITIONAL_MATCH","UNSUPPORTED","UNKNOWN","NOT_APPLICABLE")
                or any(not isinstance(r.get(k),list) for k in ("links","unmatched_source_refs",
                                                              "unresolved_operand_refs","unmatched_trace_refs"))
                or (r["status"]!="CONDITIONAL_MATCH" and r["links"])
                or (r["status"]=="CONDITIONAL_MATCH" and
                    (not r["links"] or r["unmatched_source_refs"] or r["unresolved_operand_refs"] or r["unmatched_trace_refs"]))):
            return rejected(data,page,"INVALID_WORKER_RESPONSE")
        return r
    except subprocess.TimeoutExpired:
        return rejected(data,page,"WORKER_TIMEOUT")
    except (OSError,ValueError,UnicodeError):
        return rejected(data,page,"WORKER_FAILED")


def verify(record,data,page):
    if canonical(record)!=canonical(capture_correspondence(data,page)):
        raise ValueError("Correspondence evidence mismatch")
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
