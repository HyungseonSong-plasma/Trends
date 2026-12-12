"""Audit-only font resource observations; exact source PDF remains authoritative."""
import base64
import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
import pymupdf


@dataclass(frozen=True)
class StreamEvidence:
    status: str
    key_type: str
    key_value: str
    xref: int | None
    raw_b64: str | None = None
    decoded_b64: str | None = None


@dataclass(frozen=True)
class FontObservation:
    ordinal: int
    xref: int
    engine_fields: tuple
    object_description: str
    encoding: tuple
    descriptor: tuple
    to_unicode: StreamEvidence


def stream_evidence(doc, owner, key):
    kind,value=doc.xref_get_key(owner,key)
    if kind=="null":
        return StreamEvidence("ABSENT_OR_NULL",kind,value,None)
    if kind!="xref":
        return StreamEvidence("UNSUPPORTED_KEY_TYPE",kind,value,None)
    parts=value.split()
    if len(parts)!=3 or parts[2]!="R" or not all(x.isdigit() for x in parts[:2]):
        return StreamEvidence("UNSUPPORTED_REFERENCE",kind,value,None)
    ref=int(parts[0])
    if not 0<ref<doc.xref_length() or not doc.xref_is_stream(ref):
        return StreamEvidence("NOT_A_STREAM",kind,value,ref)
    raw=doc.xref_stream_raw(ref)
    decoded=doc.xref_stream(ref)
    if not isinstance(raw,bytes) or not isinstance(decoded,bytes):
        return StreamEvidence("STREAM_UNAVAILABLE",kind,value,ref)
    return StreamEvidence("OBSERVED",kind,value,ref,
                          base64.b64encode(raw).decode("ascii"),
                          base64.b64encode(decoded).decode("ascii"))


def observe(doc,page_number):
    result=[]
    for ordinal,fields in enumerate(doc.get_page_fonts(page_number,full=True)):
        xref=fields[0]
        if not isinstance(xref,int) or not 0<xref<doc.xref_length():
            raise ValueError("Unresolved font resource; no completeness claim")
        result.append(FontObservation(ordinal,xref,tuple(fields),
                      doc.xref_object(xref,compressed=False),
                      tuple(doc.xref_get_key(xref,"Encoding")),
                      tuple(doc.xref_get_key(xref,"FontDescriptor")),
                      stream_evidence(doc,xref,"ToUnicode")))
    return tuple(result)


def snapshot(path,page_number):
    """Hash and open the same immutable byte buffer, not a separately passed document."""
    data=Path(path).read_bytes()
    with pymupdf.open(stream=data,filetype="pdf") as doc:
        return {"source_sha256":hashlib.sha256(data).hexdigest(),
                "page":page_number+1,"engine":"PyMuPDF",
                "engine_version":pymupdf.VersionBind,
                "fonts":[asdict(f) for f in observe(doc,page_number)]}
