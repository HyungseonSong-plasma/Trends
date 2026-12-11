"""Source-preserving equation hypotheses from verified integrated evidence."""
from collections import Counter
from dataclasses import dataclass
from math import isfinite
import re

from core.contracts import Page
from document.evidence import Evidence, _VerifiedEvidence
from document.contracts import StructuredDocument

EQUATION_VERSION = '0.1.0'
BBox = tuple[float, float, float, float]
GlyphRef = tuple[int, int, int, int]
_NUMBER = re.compile(r'\((\d+[a-z]?)\)\s*$', re.I)


@dataclass(frozen=True)
class Glyph:
    ref: GlyphRef
    text: str
    bbox: BBox
    origin: tuple[float, float]


@dataclass(frozen=True)
class EquationPart:
    raw_ordinal: int
    raw_text: str
    bbox: BBox
    glyphs: tuple[Glyph, ...]
    mapping: str


@dataclass(frozen=True)
class EquationSource:
    raw_run_id: str
    structure_run_id: str
    page: int
    raw_sha256: str
    detail_sha256: str
    record_sha256: str
    parts: tuple[EquationPart, ...]
    bbox: BBox
    label: str | None
    status: str
    reason: str
    version: str = EQUATION_VERSION


def _valid(box):
    return len(box) == 4 and all(map(isfinite, box)) and box[0] < box[2] and box[1] < box[3]


def _glyphs(detail):
    for bi, b in enumerate(detail['blocks']):
        for li, line in enumerate(b.get('lines', ())):
            for si, span in enumerate(line['spans']):
                for ci, c in enumerate(span['chars']):
                    box, origin = tuple(c['bbox']), tuple(c['origin'])
                    if not isinstance(c['c'], str) or len(origin) != 2 or not all(map(isfinite, origin)) or not _valid(box):
                        continue
                    yield Glyph((bi, li, si, ci), c['c'], box, origin)


def _contains(box, glyph):
    x, y = (glyph.bbox[0]+glyph.bbox[2])/2, (glyph.bbox[1]+glyph.bbox[3])/2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _page(raw, record, record_sha, relations, raw_run, structure_run):
    blocks = {b.ordinal:b for b in raw.blocks}
    labels = {b['ordinal']: b['kind'] for b in record['semantic']['blocks']}
    groups = {(i,):'semantic_equation' for i,k in labels.items() if k == 'equation'}
    for relation in relations:
        ids = tuple(relation['blocks'])
        if len(ids) != 2 or len(set(ids)) != 2 or not set(ids).issubset(blocks):
            raise ValueError('Invalid equation continuation reference')
        if any(blocks[i].kind != 'text' for i in ids):
            raise ValueError('Nontext equation continuation reference')
        groups[ids] = 'equation_continuation'
    # A unique continuation supersedes its singleton seed, not its raw evidence.
    pairs = [ids for ids in groups if len(ids) > 1]
    for ids in pairs:
        if not any(ids != other and set(ids).intersection(other) for other in pairs):
            for i in ids:
                groups.pop((i,), None)
    glyphs = tuple(_glyphs(record['detail'])) if groups else ()
    parts = {}
    for i in sorted({i for ids in groups for i in ids}):
        block = blocks[i]
        if block.kind != 'text' or block.text is None:
            raise ValueError('Equation seed is not source text')
        selected = tuple(g for g in glyphs if _valid(block.bbox) and _contains(block.bbox, g))
        source = ''.join(block.text.split())
        recovered = ''.join(''.join(g.text for g in selected).split())
        mapping = ('NO_GLYPHS' if not selected else 'MATCH_NONWHITESPACE'
                   if source == recovered else 'MISMATCH')
        parts[i] = EquationPart(i, block.text, block.bbox, selected, mapping)
    uses = Counter(g.ref for part in parts.values() for g in part.glyphs)
    result = []
    for ids, reason in sorted(groups.items()):
        selected = tuple(parts[i] for i in ids)
        boxes = [p.bbox for p in selected]
        bounds = (min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes))
        matches = [m[1] for p in selected if (m := _NUMBER.search(p.raw_text))]
        label = matches[0] if len(matches) == 1 else None
        refs = [g.ref for p in selected for g in p.glyphs]
        ambiguous = (any(ids != other and set(ids).intersection(other) for other in groups)
                     or any(uses[ref] > 1 for ref in refs) or len(matches) > 1)
        status = ('AMBIGUOUS' if ambiguous else 'PROVISIONAL' if all(p.mapping == 'MATCH_NONWHITESPACE' for p in selected)
                  else 'INCOMPLETE')
        result.append(EquationSource(raw_run,structure_run,raw.number,record['raw_sha256'],record['detail_sha256'],
                                     record_sha,selected,bounds,label,status,reason))
    return tuple(result)


def extract_equations(document: StructuredDocument, raw_pages: tuple[Page, ...],
                      configuration: dict, evidence: Evidence) -> tuple[EquationSource, ...]:
    """Verify stored evidence; return hypotheses without changing it or composing expressions."""
    return _extract_verified(document, raw_pages, evidence.verify(document, raw_pages, configuration, _snapshot=True))


def _extract_verified(document, raw_pages, snapshot: _VerifiedEvidence):
    manifest = snapshot.manifest
    by_page = {p.number:[] for p in raw_pages}
    for relation in manifest['continuations']:
        if relation['kind'] == 'equation':
            if relation['page'] not in by_page:
                raise ValueError('Equation continuation page missing')
            by_page[relation['page']].append(relation)
    return tuple(item for p, record, sha in zip(raw_pages,snapshot.pages,manifest['page_sha256'],strict=True)
                 for item in _page(p,record,sha,by_page[p.number],document.raw_run_id,document.structure_run_id))
