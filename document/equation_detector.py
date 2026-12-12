"""Experimental native-line equation hypotheses, not the default extractor.

No cross-line association, expression interpretation, or verified raw/native
equivalence is asserted. Geometry heuristics are deliberately conservative.
"""
from dataclasses import dataclass
from math import isfinite
import re

from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence
from document.equations import Glyph
from document.native_geometry import BBox, bounding_union, native_lines, valid_bbox

VERSION = '0.1.0-experimental'
_LABEL = re.compile(r'\((\d+[a-zA-Z]?\*?)\)\s*$')
_WORD = re.compile(r'[^\W\d_]{3,}',re.UNICODE)
_FUNCTIONS = frozenset(('sin','cos','tan','log','exp','min','max','lim'))
_MARKERS = frozenset('=∑∫≤≥≠≈→↔')
_CAPTION = re.compile(r'^\s*(?:fig(?:ure)?\.?|table)\s+\w+',re.I)


@dataclass(frozen=True)
class NativeEquationCandidate:
    raw_run_id: str
    structure_run_id: str
    page: int
    raw_sha256: str
    detail_sha256: str
    record_sha256: str
    line_ref: tuple[int,int]
    glyphs: tuple[Glyph,...]
    text: str
    bbox: BBox
    raw_ordinal_options: tuple[int,...]
    label: str | None
    reason: str
    status: str = 'PROVISIONAL'
    version: str = VERSION


@dataclass(frozen=True)
class _Line:
    ref: tuple[int,int]
    glyphs: tuple[Glyph,...]
    text: str
    bbox: BBox


def _intersection(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))


def _lines(detail, width, height):
    for ref, chars in native_lines(detail):
        line=detail['blocks'][ref[0]]['lines'][ref[1]]
        if tuple(line.get('dir',(1,0)))!=(1,0) or line.get('wmode',0)!=0:
            continue
        glyphs=[]
        for gref,c,b in chars:
            origin=c.get('origin',())
            if (not isinstance(c.get('c'),str) or not c['c'] or not valid_bbox(b) or
                not (0<=b[0]<b[2]<=width and 0<=b[1]<b[3]<=height) or
                len(origin)!=2 or not all(map(isfinite,origin))):
                break
            glyphs.append(Glyph(gref,c['c'],b,tuple(origin)))
        else:
            if glyphs:
                yield _Line(ref,tuple(glyphs),''.join(g.text for g in glyphs),
                            bounding_union([g.bbox for g in glyphs]))


def _compact_math(text):
    t=text.strip()
    if not t or _CAPTION.match(t) or not any(c in _MARKERS for c in t):
        return False
    return all(w.casefold() in _FUNCTIONS for w in _WORD.findall(t))


def _isolated(line,lines):
    # Surrounding wider prose is evidence for a display; absent evidence is
    # abstention, not a negative scientific determination.
    x0,y0,x1,y1=line.bbox
    h=y1-y0
    surrounding=[l for l in lines if l.ref!=line.ref and not _compact_math(l.text)
                 and not _LABEL.fullmatch(l.text.strip())
                 and len(_WORD.findall(l.text))>=3
                 and l.bbox[0]<x0 and x1<l.bbox[2]
                 and l.bbox[2]-l.bbox[0]>1.25*(x1-x0)]
    above=[l for l in surrounding if h/2<=y0-l.bbox[3]<=4*h]
    below=[l for l in surrounding if h/2<=l.bbox[1]-y1<=4*h]
    # A plausible detached label prevents claiming an unnumbered equation.
    nearby_label=any(_LABEL.fullmatch(l.text.strip()) and
                     l.bbox[0]>=x1 and l.bbox[0]-x1<=10*h and
                     abs((l.bbox[1]+l.bbox[3]-y0-y1)/2)<=h
                     for l in lines)
    return bool(above and below and not nearby_label)


def _page(document,raw,record,sha):
    if raw.geometry.rotation!=0:
        return ()
    x0,y0,x1,y1=raw.geometry.cropbox
    lines=tuple(_lines(record['detail'],x1-x0,y1-y0))
    regions=[r for r in record['semantic']['regions'] if r['kind'] in ('table','figure')]
    out=[]
    for line in lines:
        if any(valid_bbox(r['bbox']) and _intersection(line.bbox,r['bbox'])>0 for r in regions):
            continue
        label=_LABEL.search(line.text)
        body=line.text[:label.start()] if label else line.text
        if not _compact_math(body):
            continue
        if label:
            reason='same_line_numbered_math'
        elif _isolated(line,lines):
            reason='isolated_unnumbered_math'
        else:
            continue
        raw_options=tuple(sorted(b.ordinal for b in raw.blocks
            if b.kind=='text' and valid_bbox(b.bbox) and _intersection(b.bbox,line.bbox)>0))
        out.append(NativeEquationCandidate(document.raw_run_id,document.structure_run_id,raw.number,
            record['raw_sha256'],record['detail_sha256'],sha,line.ref,line.glyphs,line.text,
            line.bbox,raw_options,label[1] if label else None,reason))
    return tuple(out)


def detect_native_equations(document: StructuredDocument, raw_pages: tuple[Page,...],
                            configuration: dict, evidence: Evidence) -> tuple[NativeEquationCandidate,...]:
    """Explicit experimental entry point. All evidence is checked before detection."""
    snapshot=evidence.verify(document,raw_pages,configuration,_snapshot=True)
    return tuple(candidate for raw,record,sha in zip(raw_pages,snapshot.pages,snapshot.manifest['page_sha256'],strict=True)
                 for candidate in _page(document,raw,record,sha))
