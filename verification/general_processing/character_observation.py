"""Source-bound preservation of separate native character observation channels.

This is audit-only. A trace record is a paint observation, not a proven
original PDF text-show code occurrence. No cross-channel deduplication.
"""
import hashlib
from dataclasses import dataclass, asdict

import pymupdf
from document.evidence import canonical
from reader.pdf_reader import PDFReader
from verification.native_primitives.inventory import encode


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


def strict_detail(page):
    flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    flags &= ~(pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE |
               pymupdf.TEXT_USE_GID_FOR_UNKNOWN_UNICODE)
    return page.get_text("rawdict",flags=flags,sort=False)


def capture(data,page_number):
    if not isinstance(data,bytes):
        raise TypeError("Immutable PDF bytes required")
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
