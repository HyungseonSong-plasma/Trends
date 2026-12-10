"""Physical whitespace subregions; never infer semantic objects or reading order."""
from dataclasses import dataclass

from research_app.core.contracts import Page, RawBlock
from research_app.document.layout import PageLayout, analyze_page

REGION_VERSION = '0.1.0'
# Experimental relative whitespace threshold; not a paragraph boundary.
VERTICAL_GAP_FRACTION = .025


@dataclass(frozen=True)
class PhysicalRegion:
    ordinal: int
    layout_region_index: int
    bbox: tuple[float, float, float, float]
    block_ordinals: tuple[int, ...]


@dataclass(frozen=True)
class PageSegmentation:
    layout: PageLayout
    regions: tuple[PhysicalRegion, ...]


def _components(blocks: list[RawBlock], gap: float) -> list[list[RawBlock]]:
    groups: list[list[RawBlock]] = []
    bottom = 0.
    for block in sorted(blocks, key=lambda b: (b.bbox[1], b.ordinal)):
        if not groups or block.bbox[1] - bottom > gap:
            groups.append([])
            bottom = block.bbox[3]
        else:
            bottom = max(bottom, block.bbox[3])
        groups[-1].append(block)
    return groups


def segment_page(page: Page) -> PageSegmentation:
    """Segment each placed layout region; retain unresolved blocks in layout.

    Bounding boxes use the raw coordinate frame, including partial outside
    geometry. Region order is geometric, not a replacement for reading order.
    """
    layout = analyze_page(page)
    x0, y0, x1, y1 = page.geometry.rendered_rect
    height = x1 - x0 if page.geometry.rotation in (90, 270) else y1 - y0
    gap = VERTICAL_GAP_FRACTION * height
    by_id = {block.ordinal: block for block in page.blocks}
    regions = []
    for index, parent in enumerate(layout.regions):
        rank = {ordinal: i for i, ordinal in enumerate(parent.block_ordinals)}
        blocks = [by_id[ordinal] for ordinal in parent.block_ordinals]
        for group in _components(blocks, gap):
            bbox = (min(b.bbox[0] for b in group), min(b.bbox[1] for b in group),
                    max(b.bbox[2] for b in group), max(b.bbox[3] for b in group))
            ids = tuple(sorted((b.ordinal for b in group), key=rank.__getitem__))
            regions.append(PhysicalRegion(len(regions), index, bbox, ids))
    return PageSegmentation(layout, tuple(regions))
