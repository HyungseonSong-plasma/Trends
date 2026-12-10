"""Provisional semantic evidence, not a final document partition or hierarchy."""
from dataclasses import dataclass
from math import isfinite
import re

from core.contracts import Page, TextFragment
from document.contracts import ObjectType
from document.objects import PageObjectCandidates, detect_page_objects
from document.text_geometry import TextGrid, detect_text_grids

SEMANTIC_VERSION = '0.1.0'
MAX_CAPTION_GAP = .04
MIN_CAPTION_OVERLAP = .5
_CAPTION = re.compile(r'^(fig(?:ure)?\.?|table)\s+([0-9]+[a-z]?|[IVXLCDM]+)(?:[.:]|\s*\n)', re.I)
_HEADING = re.compile(r'^(?:[IVXLCDM]+\.|\d+(?:\.\d+)*\.?)[ \t]+[A-Za-z][^\n]{2,100}$')
_NUMBERED = re.compile(r'\(\d+[a-z]?\)\s*$')
_WORD = re.compile(r'[^\W\d_]{3,}', re.UNICODE)
_SENTENCE = re.compile(r'[.!?](?:\s|$)')
BBox = tuple[float, float, float, float]


@dataclass(frozen=True)
class BlockLabel:
    ordinal: int
    kind: ObjectType
    reason: str


@dataclass(frozen=True)
class RegionHypothesis:
    kind: ObjectType
    bbox: BBox
    raw_ordinals: tuple[int, ...]
    grid: TextGrid | None
    caption_options: tuple[int, ...]
    reason: str


@dataclass(frozen=True)
class PageSemantics:
    physical: PageObjectCandidates
    blocks: tuple[BlockLabel, ...]
    regions: tuple[RegionHypothesis, ...]
    detail_sha256: str | None


def _caption(text):
    match = _CAPTION.match(text)
    if match:
        return ObjectType.TABLE if match[1].lower() == 'table' else ObjectType.FIGURE
    return None


def _label(text):
    if _caption(text):
        return ObjectType.CAPTION, 'explicit_caption_anchor'
    words = _WORD.findall(text)
    if _NUMBERED.search(text) and any(c in text for c in '=∑∫≤≥') and len(words) <= 7:
        return ObjectType.EQUATION, 'numbered_math_like_block'
    if _HEADING.fullmatch(text) and text[-1] not in '.!?;:':
        return ObjectType.SECTION, 'numbered_heading_candidate'
    if len(words) >= 12 and _SENTENCE.search(text):
        return ObjectType.PARAGRAPH, 'prose_like_block'
    return ObjectType.UNKNOWN, 'insufficient_text_evidence'


def _visible(box, width, height):
    return (all(map(isfinite, box)) and 0 <= box[0] < box[2] <= width
            and 0 <= box[1] < box[3] <= height)


def _overlap(a0, a1, b0, b1):
    return max(0., min(a1, b1)-max(a0, b0))


def _adjacent(box, caption, kind, width, height):
    x = _overlap(box[0], box[2], caption[0], caption[2])
    y = _overlap(box[1], box[3], caption[1], caption[3])
    if x >= MIN_CAPTION_OVERLAP * min(box[2]-box[0], caption[2]-caption[0]):
        below = caption[1]-box[3]
        above = box[1]-caption[3]
        if 0 <= below <= MAX_CAPTION_GAP*height or (kind == ObjectType.TABLE and 0 <= above <= MAX_CAPTION_GAP*height):
            return True
    if y >= MIN_CAPTION_OVERLAP * min(box[3]-box[1], caption[3]-caption[1]):
        gap = max(caption[0]-box[2], box[0]-caption[2])
        return 0 <= gap <= MAX_CAPTION_GAP*width
    return False


def classify_page(page: Page, fragments: tuple[TextFragment, ...] = (), *,
                  detail_sha256: str | None = None) -> PageSemantics:
    """Keep source labels and overlapping region hypotheses separate.

    A digest identifies the caller's detail snapshot; the caller must persist it.
    No source text, OCR, or physical reading order is modified.
    """
    if (fragments or detail_sha256 is not None) and (not isinstance(detail_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', detail_sha256)):
        raise ValueError('Expected detail snapshot SHA-256')
    physical = detect_page_objects(page)
    g = page.geometry
    x0, y0, x1, y1 = g.rendered_rect
    width, height = (y1-y0, x1-x0) if g.rotation in (90, 270) else (x1-x0, y1-y0)
    unresolved = set(physical.segmentation.layout.unresolved)
    labels = []
    captions = []
    for block in sorted(page.blocks, key=lambda b: b.ordinal):
        text = (block.text or '').strip()
        if block.ordinal in unresolved or not _visible(block.bbox, width, height):
            kind, reason = ObjectType.UNKNOWN, 'unresolved_geometry'
        elif block.kind != 'text':
            kind, reason = ObjectType.UNKNOWN, 'nontext_block'
        else:
            kind, reason = _label(text)
            if kind == ObjectType.CAPTION:
                captions.append((block.ordinal, block.bbox, _caption(text)))
        labels.append(BlockLabel(block.ordinal, kind, reason))
    candidates = [(c.bbox, c.block_ordinals, None, c.kind == 'raster_image')
                  for c in physical.candidates if c.kind == 'raster_image'
                  or (not fragments and c.kind == 'aligned_text_grid')]
    candidates.extend((grid.bbox, (), grid, False)
                      for grid in detect_text_grids(fragments, width, generalized=True))
    options = []
    for box, _, _, raster in candidates:
        options.append(tuple((i, kind) for i, cap, kind in captions
                             if _visible(box, width, height) and (raster or kind == ObjectType.TABLE)
                             and _adjacent(box, cap, kind, width, height)))
    counts = {}
    for row in options:
        for i, _ in row:
            counts[i] = counts.get(i, 0)+1
    promoted = {j for j, row in enumerate(options) if len(row) == 1 and counts[row[0][0]] == 1}
    conflicts = set()
    for j in promoted:
        a = candidates[j][0]
        for k in promoted:
            if k > j:
                b = candidates[k][0]
                if _overlap(a[0], a[2], b[0], b[2]) and _overlap(a[1], a[3], b[1], b[3]):
                    conflicts.update((j, k))
    regions = []
    for j, (box, ids, grid, _) in enumerate(candidates):
        row = options[j]
        if j in conflicts:
            kind, reason = ObjectType.UNKNOWN, 'overlapping_promotions'
        elif j in promoted:
            kind, reason = row[0][1], 'unique_caption_adjacency'
        else:
            kind, reason = ObjectType.UNKNOWN, 'ambiguous_caption' if row else 'no_caption_evidence'
        regions.append(RegionHypothesis(kind, box, ids, grid, tuple(i for i, _ in row), reason))
    return PageSemantics(physical, tuple(labels), tuple(regions), detail_sha256)
