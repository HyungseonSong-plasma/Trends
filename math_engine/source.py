"""Immutable page evidence, independent of reader implementations."""
from dataclasses import dataclass, fields, is_dataclass
from enum import StrEnum
from hashlib import sha256
import json
from math import isfinite

VERSION = "1.0"
BBox = tuple[float, float, float, float]
Point = tuple[float, float]
Matrix = tuple[float, float, float, float, float, float]

class EvidenceStatus(StrEnum):
    OBSERVED = "OBSERVED"
    INFERRED = "INFERRED"
    UNKNOWN = "UNKNOWN"
    NOT_EVALUATED = "NOT_EVALUATED"
    NOT_APPLICABLE = "NOT_APPLICABLE"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def canonical(value):
    def plain(x):
        if is_dataclass(x):
            return {f.name: plain(getattr(x,f.name)) for f in fields(x)}
        if isinstance(x, tuple):
            return [plain(v) for v in x]
        if isinstance(x, dict):
            return {k: plain(v) for k,v in x.items()}
        return x
    return json.dumps(plain(value),sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("utf-8")

def digest(value):
    return sha256(canonical(value)).hexdigest()

def is_sha(s):
    return isinstance(s,str) and len(s)==64 and all(c in "0123456789abcdef" for c in s)

def valid_box(b):
    return len(b)==4 and all(isfinite(x) for x in b) and b[0]<b[2] and b[1]<b[3]

def unique(values):
    return len(values)==len(set(values))

@dataclass(frozen=True)
class SourceSnapshot:
    pdf_sha256: str
    page: int
    adapter: str
    adapter_version: str
    extraction_sha256: str
    schema_version: str = VERSION
    def __post_init__(self):
        require(is_sha(self.pdf_sha256) and is_sha(self.extraction_sha256),"Invalid snapshot digest")
        require(self.page>=1 and bool(self.adapter and self.adapter_version),"Invalid snapshot identity")
        require(self.schema_version==VERSION,"Unsupported schema")
    @property
    def id(self):
        return digest(self)

@dataclass(frozen=True)
class CoordinateFrame:
    width: float
    height: float
    media_box: BBox
    crop_box: BBox
    rotation: int
    native_to_page: Matrix
    # Canonical frame: unrotated visible page, points, top-left origin.
    def __post_init__(self):
        require(isfinite(self.width) and isfinite(self.height) and self.width>0 and self.height>0,"Invalid page extent")
        require(valid_box(self.media_box) and valid_box(self.crop_box),"Invalid native boxes")
        require(self.rotation in (0,90,180,270),"Invalid page rotation")
        m=self.native_to_page
        require(len(m)==6 and all(isfinite(x) for x in m) and m[0]*m[3]-m[1]*m[2]!=0,"Invalid frame transform")

@dataclass(frozen=True)
class Capability:
    name: str
    status: EvidenceStatus
    detail: str
    def __post_init__(self):
        require(bool(self.name and self.detail),"Missing capability explanation")
        require(isinstance(self.status,EvidenceStatus),"Invalid evidence status")

@dataclass(frozen=True)
class SourceRef:
    snapshot_id: str
    kind: str
    local_id: str
    def __post_init__(self):
        require(is_sha(self.snapshot_id) and self.kind in ("font","glyph","paint","image") and bool(self.local_id),"Invalid source reference")

@dataclass(frozen=True)
class FontEvidence:
    ref: SourceRef
    name: str | None
    font_type: str | None
    encoding: str | None
    cmap_sha256: str | None
    program_sha256: str | None
    provenance: tuple[str,...]
    def __post_init__(self):
        require(self.ref.kind=="font" and bool(self.provenance),"Invalid font evidence")
        require(all(v is None or is_sha(v) for v in (self.cmap_sha256,self.program_sha256)),"Invalid font digest")

@dataclass(frozen=True)
class GlyphEvidence:
    ref: SourceRef
    bbox: BBox
    origin: Point
    unicode_observed: str | None
    font_ref: SourceRef | None
    glyph_id: int | None
    character_code_hex: str | None
    font_size: float | None
    transform: Matrix | None
    native_order: int | None
    provenance: tuple[str,...]
    def __post_init__(self):
        require(self.ref.kind=="glyph" and valid_box(self.bbox),"Invalid glyph geometry")
        require(len(self.origin)==2 and all(isfinite(x) for x in self.origin),"Invalid origin")
        require(self.font_ref is None or self.font_ref.kind=="font","Invalid font reference")
        require(self.glyph_id is None or self.glyph_id>=0,"Invalid glyph ID")
        code=self.character_code_hex
        require(code is None or (len(code)>0 and len(code)%2==0 and all(c in "0123456789abcdef" for c in code)),"Invalid character code")
        require(self.font_size is None or (isfinite(self.font_size) and self.font_size>0),"Invalid font size")
        require(self.transform is None or (len(self.transform)==6 and all(isfinite(x) for x in self.transform)),"Invalid glyph transform")
        require(self.native_order is None or self.native_order>=0,"Invalid source order")
        require(bool(self.provenance),"Missing glyph provenance")

@dataclass(frozen=True)
class PaintEvidence:
    ref: SourceRef
    bbox: BBox
    primitive: str
    geometry: tuple[float,...]
    visibility: EvidenceStatus
    provenance: tuple[str,...]
    def __post_init__(self):
        require(self.ref.kind in ("paint","image") and valid_box(self.bbox),"Invalid paint bounds")
        require(bool(self.primitive and self.provenance) and all(isfinite(x) for x in self.geometry),"Invalid paint evidence")
        require(isinstance(self.visibility,EvidenceStatus),"Invalid visibility")

@dataclass(frozen=True)
class PageIR:
    snapshot: SourceSnapshot
    frame: CoordinateFrame
    capabilities: tuple[Capability,...]
    fonts: tuple[FontEvidence,...]
    glyphs: tuple[GlyphEvidence,...]
    paints: tuple[PaintEvidence,...]
    warnings: tuple[str,...] = ()
    def __post_init__(self):
        refs=tuple(x.ref for x in (*self.fonts,*self.glyphs,*self.paints))
        require(unique(refs) and all(r.snapshot_id==self.snapshot.id for r in refs),"Foreign or duplicate source identity")
        font_refs={f.ref for f in self.fonts}
        require(all(g.font_ref is None or g.font_ref in font_refs for g in self.glyphs),"Missing font evidence")
        require(unique(tuple(c.name for c in self.capabilities)),"Duplicate capability")
    @property
    def id(self):
        return digest(self)
    @property
    def layout_refs(self):
        return frozenset(x.ref for x in (*self.glyphs,*self.paints))
