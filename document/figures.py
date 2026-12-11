"""Source-preserving figure hypotheses, without visual interpretation."""
from collections import Counter
from dataclasses import dataclass, replace
from math import isfinite
import re

from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence, _VerifiedEvidence

FIGURE_VERSION = '0.1.0'
BBox = tuple[float, float, float, float]
GlyphRef = tuple[int, int, int, int]
_CAPTION = re.compile(r'^fig(?:ure)?\.?\s+([0-9]+[a-z]?|[IVXLCDM]+)(?:[.:]|\s*\n)', re.I)
_PANEL = re.compile(r'\(([a-z])\)')


@dataclass(frozen=True)
class FigureText:
    line: tuple[int, int]
    bbox: BBox
    glyph_refs: tuple[GlyphRef, ...]
    native_text: str
    panel_marker_candidate: str | None


@dataclass(frozen=True)
class FigureCaption:
    raw_ordinal: int
    raw_text: str
    bbox: BBox
    label: str | None
    glyph_refs: tuple[GlyphRef, ...]
    mapping: str
    panel_mentions: tuple[str, ...]
    continuation_options: tuple[int, ...] = ()


@dataclass(frozen=True)
class FigureSource:
    raw_run_id: str
    structure_run_id: str
    page: int
    region_index: int
    raw_sha256: str
    detail_sha256: str
    record_sha256: str
    bbox: BBox
    image_ordinals: tuple[int, ...]
    captions: tuple[FigureCaption, ...]
    figure_text: tuple[FigureText, ...]
    status: str
    reason: str
    axes: str = 'NOT_EVALUATED'
    legend: str = 'NOT_EVALUATED'
    panel_geometry: str = 'NOT_EVALUATED'
    version: str = FIGURE_VERSION


def _valid(box):
    return len(box) == 4 and all(map(isfinite, box)) and box[0] < box[2] and box[1] < box[3]


def _inside(box, glyph):
    x, y = (glyph[0]+glyph[2])/2, (glyph[1]+glyph[3])/2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _native(detail):
    lines = []
    for bi, block in enumerate(detail['blocks']):
        for li, line in enumerate(block.get('lines', ())):
            glyphs = []
            for si, span in enumerate(line['spans']):
                for ci, char in enumerate(span['chars']):
                    box = tuple(char['bbox'])
                    if _valid(box) and isinstance(char['c'], str):
                        glyphs.append(((bi,li,si,ci), char['c'], box))
            lines.append(((bi,li), tuple(glyphs)))
    return lines


def _text_in(box, lines):
    result = []
    for line, glyphs in lines:
        selected = [(ref,text,b) for ref,text,b in glyphs if _inside(box,b)]
        if not selected:
            continue
        text = ''.join(s[1] for s in selected)
        bounds = (min(s[2][0] for s in selected),min(s[2][1] for s in selected),
                  max(s[2][2] for s in selected),max(s[2][3] for s in selected))
        marker = _PANEL.fullmatch(text.strip())
        result.append(FigureText(line,bounds,tuple(s[0] for s in selected),text,marker[1] if marker else None))
    return tuple(result)


def _caption(block, lines):
    if block.kind != 'text' or block.text is None or not _valid(block.bbox):
        raise ValueError('Invalid figure caption source')
    match = _CAPTION.match(block.text.strip())
    selected = _text_in(block.bbox,lines)
    refs = tuple(ref for t in selected for ref in t.glyph_refs)
    text = ''.join(t.native_text for t in selected)
    mapping = ('NO_GLYPHS' if not refs else 'MATCH_NONWHITESPACE' if
               ''.join(text.split()) == ''.join(block.text.split()) else 'MISMATCH')
    return FigureCaption(block.ordinal,block.text,block.bbox,match[1] if match else None,
                         refs,mapping,tuple(dict.fromkeys(_PANEL.findall(block.text))))


def extract_figures(document: StructuredDocument, raw_pages: tuple[Page, ...],
                    configuration: dict, evidence: Evidence) -> tuple[FigureSource, ...]:
    """Verify snapshots and retain only existing semantic figure hypotheses."""
    return _extract_verified(document, raw_pages, evidence.verify(document, raw_pages, configuration, _snapshot=True))


def _extract_verified(document, raw_pages, snapshot: _VerifiedEvidence):
    manifest = snapshot.manifest
    nodes = {(n['page'],n['source_kind'],n['source_index']):n for n in manifest['nodes']}
    continuation = {}
    for relation in manifest['continuations']:
        if relation['kind'] != 'caption':
            continue
        a,b = relation['blocks']
        continuation.setdefault((relation['page'],a),[]).append(b)
    out = []
    for raw, record, sha in zip(raw_pages,snapshot.pages,manifest['page_sha256'],strict=True):
        regions = [(i,r) for i,r in enumerate(record['semantic']['regions']) if r['kind']=='figure']
        if not regions:
            continue
        lines = _native(record['detail'])
        blocks = {b.ordinal:b for b in raw.blocks}
        for i,region in regions:
            box = tuple(region['bbox']); ids = tuple(region['raw_ordinals']); options = tuple(region['caption_options'])
            if not _valid(box) or len(ids)!=len(set(ids)) or len(options)!=len(set(options)):
                raise ValueError('Invalid figure region')
            if any(blocks[k].kind!='raster_image' or not _valid(blocks[k].bbox) for k in ids):
                raise ValueError('Invalid figure image reference')
            if any(not (box[0]<=blocks[k].bbox[0]<blocks[k].bbox[2]<=box[2] and
                        box[1]<=blocks[k].bbox[1]<blocks[k].bbox[3]<=box[3]) for k in ids):
                raise ValueError('Image outside figure region')
            captions = tuple(replace(_caption(blocks[k],lines),
                                     continuation_options=tuple(continuation.get((raw.number,k),()))) for k in options)
            for c in captions:
                if (len(c.continuation_options)!=len(set(c.continuation_options)) or
                        any(k==c.raw_ordinal or k not in blocks or blocks[k].kind!='text' for k in c.continuation_options)):
                    raise ValueError('Invalid figure caption continuation')
            owned = all(nodes[raw.number,'raw',k]['parent']==nodes[raw.number,'region',i]['id'] for k in (*ids,*options))
            text = _text_in(box,lines)
            overlap = set(g for t in text for g in t.glyph_refs)&set(g for c in captions for g in c.glyph_refs)
            if len(captions)>1 or overlap or (options and not owned):
                status, reason = 'AMBIGUOUS','COMPETING_SOURCE_ASSOCIATION'
            elif not ids or not captions or any(c.label is None or c.mapping!='MATCH_NONWHITESPACE' for c in captions):
                status, reason = 'INCOMPLETE','MISSING_OR_INCOMPLETE_SOURCE'
            else:
                status, reason = 'PROVISIONAL','RASTER_CAPTION_EVIDENCE'
            out.append(FigureSource(document.raw_run_id,document.structure_run_id,raw.number,i,
                                    record['raw_sha256'],record['detail_sha256'],sha,box,ids,captions,text,status,reason))
    # A caption or image occurrence cannot be uniquely assigned to multiple figures.
    usage = Counter((f.page,k) for f in out for k in (*f.image_ordinals,*(c.raw_ordinal for c in f.captions)))
    glyph_usage = Counter((f.page,ref) for f in out for ref in _refs(f))
    return tuple(replace(f,status='AMBIGUOUS',reason='SHARED_RAW_SOURCE')
                 if any(usage[f.page,k]>1 for k in (*f.image_ordinals,*(c.raw_ordinal for c in f.captions)))
                 else replace(f,status='AMBIGUOUS',reason='SHARED_GLYPH_SOURCE')
                 if any(glyph_usage[f.page,ref]>1 for ref in _refs(f)) else f for f in out)


def _refs(figure):
    return {r for item in (*figure.captions,*figure.figure_text) for r in item.glyph_refs}
