"""Conditional ordered-channel correspondence, trusted authored fixtures only.

No inferred geometry, source identity from appearance, or rawdict deduplication.
A successful link is conditional on the native channel preserving source order.
"""
from io import BytesIO
import hashlib
import json

from pypdf import PdfReader
from pypdf.generic import NameObject
from document.evidence import canonical
from .source_character_inventory import inventory
from .character_observation import capture, serialize

MODES={0:(0,),1:(1,),2:(0,1),3:(3,)}


def check_font(data,page,source):
    doc=PdfReader(BytesIO(data),strict=True)
    fonts=doc.pages[page-1]["/Resources"]["/Font"]
    for name in {r["font_resource"] for r in source["occurrences"]}:
        f=fonts[NameObject(name)].get_object()
        if (f.get("/Subtype")!="/Type1" or f.get("/BaseFont")!="/Helvetica"
                or f.get("/Encoding")!="/WinAnsiEncoding" or "/ToUnicode" in f
                or "/FontDescriptor" in f or "/Widths" in f):
            return False
    return True


def match_ordered(rows,tokens):
    """Partition by maximal equal-mode runs, with fixed token count per run.

    tokens: (span ordinal, char ordinal, Unicode codepoint, paint type).
    Mode 2 admits either ordering of fill/stroke channels, each ordered.
    A run's length is forced by its source count, so partitions are unique
    under the declared assumption. This is NOT a proof of engine order.
    """
    links=[]
    if any(r["render_mode"] not in MODES or not 32<=r["source_code"]<=126 for r in rows):
        return None,"UNSUPPORTED_CODE_OR_MODE"
    if len({tuple(t[:2]) for t in tokens})!=len(tokens):
        return None,"DUPLICATE_TRACE_REFERENCE"
    start=cursor=0
    while start<len(rows):
        mode=rows[start]["render_mode"]
        end=start+1
        while end<len(rows) and rows[end]["render_mode"]==mode:
            end+=1
        kinds=MODES[mode]
        count=end-start
        chunk=tokens[cursor:cursor+count*len(kinds)]
        if len(chunk)!=count*len(kinds) or any(t[3] not in kinds for t in chunk):
            return None,"PAINT_RUN_MISMATCH"
        channels={k:[t for t in chunk if t[3]==k] for k in kinds}
        expected=[r["source_code"] for r in rows[start:end]]
        if any([t[2] for t in channels[k]]!=expected for k in kinds):
            return None,"CODEPOINT_OR_ORDER_MISMATCH"
        for j,r in enumerate(rows[start:end]):
            links.append({"source_ref":[r["operator_index"],r["operand_index"],r["byte_offset"]],
                          "source_code":r["source_code"],
                          "trace_refs":[list(channels[k][j][:2]) for k in kinds],
                          "paint_types":list(kinds)})
        cursor+=len(chunk)
        start=end
    if cursor!=len(tokens):
        return None,"EXTRA_TRACE_RECORDS"
    return links,None


def reconcile(data,page,*,trusted_fixture=False):
    source=inventory(data,page,trusted_fixture=trusted_fixture)
    out={"source_sha256":source["source_sha256"],"page":page,
         "source_inventory":source,"observation":None,
         "status":"UNSUPPORTED","reason":source["reason"],"links":[],
         "unmatched_source_refs":[[r["operator_index"],r["operand_index"],r["byte_offset"]]
                                  for r in source["occurrences"]],
         "unmatched_trace_refs":[],
         "assumption":"Ordered source-mode runs; ordered codepoints within each paint channel",
         "rawdict_correspondence":"NOT_EVALUATED"}
    if source["status"]!="PASS":
        return out
    obs=capture(data,page)
    if obs.source_sha256!=source["source_sha256"]:
        raise ValueError("Source identity mismatch")
    out["observation"]=json.loads(serialize(obs))
    spans=json.loads(obs.texttrace_json)
    tokens=[(r.span_index,r.char_index,r.codepoint,spans[r.span_index]["type"])
            for r in obs.trace_refs]
    out["unmatched_trace_refs"]=[list(t[:2]) for t in tokens]
    if not check_font(data,page,source):
        out["reason"]="UNSUPPORTED_FONT_MAPPING"
        return out
    links,reason=match_ordered(source["occurrences"],tokens)
    if links is None:
        out.update(status="UNKNOWN" if reason!="UNSUPPORTED_CODE_OR_MODE" else "UNSUPPORTED",reason=reason)
        return out
    out.update(status="CONDITIONAL_MATCH",reason=None,links=links,
               unmatched_source_refs=[],unmatched_trace_refs=[])
    return out


def verify(record,data,page,*,trusted_fixture=False):
    if canonical(record)!=canonical(reconcile(data,page,trusted_fixture=trusted_fixture)):
        raise ValueError("Correspondence replay mismatch")
    return True
