"""Source-bound preservation of separate native character observation channels.

Read-only product API. A trace record is a paint observation, not a proven
original PDF text-show code occurrence. No cross-channel deduplication.
"""
import hashlib
import json
from math import isfinite
from dataclasses import dataclass, asdict

import pymupdf
from reader.pdf_reader import PDFReader
MAX_SOURCE_BYTES=100*1024*1024
SCHEMA_VERSION="1.0"


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)


def encode(value):
    """Lossless JSON-compatible snapshot of supported native values."""
    if isinstance(value,(pymupdf.Point,pymupdf.Rect,pymupdf.Quad,pymupdf.Matrix)):
        return {"native_type":type(value).__name__,"values":[encode(x) for x in value]}
    if isinstance(value,dict):
        return {k:encode(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):
        return [encode(v) for v in value]
    if isinstance(value,float) and not isfinite(value):
        return {"nonfinite_float":repr(value)}
    if value is None or isinstance(value,(str,int,float,bool)):
        return value
    raise TypeError("Unsupported native evidence type: "+type(value).__name__)


@dataclass(frozen=True)
class TraceRef:
    span_index: int
    char_index: int
    codepoint: int
    glyph_id: int
    mapping_status: str


@dataclass(frozen=True)
class CharacterObservation:
    source_sha256: str
    page_number: int
    engine_version: str
    rawdict_json: str
    strict_rawdict_json: str
    texttrace_json: str
    trace_refs: tuple
    schema_version: str=SCHEMA_VERSION


def strict_detail(page):
    flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    flags &= ~(pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE |
               pymupdf.TEXT_USE_GID_FOR_UNKNOWN_UNICODE)
    return page.get_text("rawdict",flags=flags,sort=False)


def capture(data,page_number):
    if not isinstance(data,bytes):
        raise TypeError("Immutable PDF bytes required")
    if not 0<len(data)<=MAX_SOURCE_BYTES or not data.startswith(b"%PDF-"):
        raise ValueError("Expected bounded PDF source bytes")
    with pymupdf.open(stream=data,filetype="pdf") as doc:
        PDFReader()._check(doc)
        if type(page_number) is not int or not 1<=page_number<=len(doc):
            raise ValueError("Invalid page number")
        p=doc[page_number-1]
        raw=PDFReader._detail(p)
        strict=strict_detail(p)
        trace=p.get_texttrace()
        refs=[]
        for si,span in enumerate(trace):
            for ci,char in enumerate(span["chars"]):
                cp,gid=char[:2]
                if type(cp) is not int or type(gid) is not int:
                    raise ValueError("Unsupported trace character record")
                status=("REPLACEMENT_OR_LITERAL" if cp==0xfffd else
                        "INVALID_CODEPOINT" if not 0<=cp<=0x10ffff or 0xd800<=cp<=0xdfff else
                        "OBSERVED_UNVERIFIED")
                refs.append(TraceRef(si,ci,cp,gid,status))
        return CharacterObservation(hashlib.sha256(data).hexdigest(),page_number,
            pymupdf.VersionBind,canonical(encode(raw)),canonical(encode(strict)),
            canonical(encode(trace)),tuple(refs))


def serialize(record):
    return canonical(asdict(record))


def verify(record,data,page_number):
    if record!=capture(data,page_number):
        raise ValueError("Character observation/source mismatch")
    return True
