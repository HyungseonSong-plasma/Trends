"""Conservative physical object candidates, never semantic classification."""
from dataclasses import dataclass
from typing import Literal

from research_app.core.contracts import Page, RawBlock
from research_app.document.regions import PageSegmentation, segment_page

OBJECT_VERSION = '0.1.0'
# Experimental alignment tolerance relative to the smallest text box height.
ALIGNMENT_FRACTION = .25
CandidateKind = Literal['text_group', 'aligned_text_grid', 'raster_image', 'unknown']


@dataclass(frozen=True)
class PhysicalObjectCandidate:
    ordinal: int
    region_ordinal: int
    kind: CandidateKind
    bbox: tuple[float, float, float, float]
    block_ordinals: tuple[int, ...]


@dataclass(frozen=True)
class PageObjectCandidates:
    segmentation: PageSegmentation
    candidates: tuple[PhysicalObjectCandidate, ...]
    warnings: tuple[str, ...]


def _aligned_grid(blocks: list[RawBlock]) -> bool:
    if len(blocks) < 4 or any(not b.text or not b.text.strip() or
                              len(b.text.splitlines()) != 1 or
                              (b.attributes or {}).get('unresolved') for b in blocks):
        return False
    rows: list[list[RawBlock]] = []
    bottom = 0.
    for block in sorted(blocks, key=lambda b: (b.bbox[1], b.ordinal)):
        if not rows or block.bbox[1] >= bottom:
            rows.append([])
            bottom = block.bbox[3]
        else:
            bottom = min(bottom, block.bbox[3])
        rows[-1].append(block)
    if len(rows) < 2 or len(rows[0]) < 2:
        return False
    tolerance = ALIGNMENT_FRACTION * min(b.bbox[3] - b.bbox[1] for b in blocks)
    starts = sorted(b.bbox[0] for b in rows[0])
    for row in rows:
        row.sort(key=lambda b: (b.bbox[0], b.ordinal))
        if len(row) != len(starts) or any(a.bbox[2] > b.bbox[0] for a, b in zip(row, row[1:])):
            return False
        if any(abs(b.bbox[0] - x) > tolerance for b, x in zip(row, starts)):
            return False
    return True


def detect_page_objects(page: Page) -> PageObjectCandidates:
    """Preserve segmentation and return parent-local candidates, not reading order."""
    segmentation = segment_page(page)
    by_id = {b.ordinal: b for b in page.blocks}
    candidates = []
    ambiguous = segmentation.layout.gutter is not None
    for region in segmentation.regions:
        blocks = [by_id[i] for i in region.block_ordinals]
        texts = [b for b in blocks if b.kind == 'text']
        grid = len(texts) == len(blocks) and _aligned_grid(texts)
        ambiguous |= grid
        text_pending = True
        for block in blocks:
            kind: CandidateKind
            if block.kind == 'text':
                if not text_pending:
                    continue
                text_pending = False
                group = texts
                kind = 'aligned_text_grid' if grid else 'text_group'
            else:
                group = [block]
                kind = 'raster_image' if block.kind == 'raster_image' else 'unknown'
            bbox = (min(b.bbox[0] for b in group), min(b.bbox[1] for b in group),
                    max(b.bbox[2] for b in group), max(b.bbox[3] for b in group))
            candidates.append(PhysicalObjectCandidate(len(candidates), region.ordinal, kind,
                                                      bbox, tuple(b.ordinal for b in group)))
    warnings = ['SEMANTIC_OBJECT_TYPE_UNDETERMINED', 'VECTOR_GRAPHICS_NOT_ASSESSED']
    if ambiguous:
        warnings.append('TABLE_COLUMN_AMBIGUITY')
    return PageObjectCandidates(segmentation, tuple(candidates), tuple(warnings))
