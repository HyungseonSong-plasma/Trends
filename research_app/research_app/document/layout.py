"""Conservative physical page layout and provisional reading order.

Works on the public raw contract; does not classify scientific objects.
A gutter is evidence for two regions, never proof of semantic reading order.
"""
from bisect import bisect_right
from dataclasses import dataclass
from math import isfinite
from typing import Literal

from research_app.core.contracts import Page, RawBlock

LAYOUT_VERSION = '0.3.0'
# Dimensionless experimental thresholds, relative to visible page size.
MIN_ANCHOR_WIDTH = .23
MAX_ANCHOR_WIDTH = .55
MIN_GUTTER_WIDTH = .015
MIN_VERTICAL_SUPPORT = .08
CENTRAL_CUT_MIN = .30
CENTRAL_CUT_MAX = .70
PAGE_EDGE_TOLERANCE_PT = .001
MIN_ANCHORS_PER_SIDE = 3
ROW_TOP_TOLERANCE = .25
ROW_MAX_HEIGHT_RATIO = 1.5


@dataclass(frozen=True)
class LayoutRegion:
    kind: Literal['left', 'right', 'spanning', 'undetermined']
    block_ordinals: tuple[int, ...]


@dataclass(frozen=True)
class PageLayout:
    page: int
    gutter: tuple[float, float] | None
    regions: tuple[LayoutRegion, ...]
    unresolved: tuple[int, ...]
    warnings: tuple[str, ...]

    @property
    def reading_order(self) -> tuple[int, ...]:
        """Provisional order of placed blocks; unresolved IDs remain separate."""
        return tuple(i for region in self.regions for i in region.block_ordinals)


def _valid(block: RawBlock) -> bool:
    x0, y0, x1, y1 = block.bbox
    return all(map(isfinite, block.bbox)) and x0 < x1 and y0 < y1


def _page_size(page: Page) -> tuple[float, float]:
    x0, y0, x1, y1 = page.geometry.rendered_rect
    width, height = x1 - x0, y1 - y0
    if not all(map(isfinite, (width, height))) or min(width, height) <= 0:
        raise ValueError('Invalid visible page size')
    rotation = page.geometry.rotation
    if rotation not in (0, 90, 180, 270):
        raise ValueError('Unsupported page rotation')
    return (height, width) if rotation in (90, 270) else (width, height)


class _VerticalCoverage:
    """Compressed y-interval tree: union lengths on each side and both sides.

    A node's cover counts represent intervals covering the whole node; child
    lengths describe additional partial coverage. Updates cost O(log N).
    """
    def __init__(self, anchors: list[RawBlock]):
        self.edges = sorted({v for b in anchors for v in (b.bbox[1], b.bbox[3])})
        self.index = {v: i for i, v in enumerate(self.edges)}
        size = 4 * len(self.edges)
        self.count = [[0] * size for _ in range(2)]
        self.length = [[0.] * size for _ in range(3)]

    @property
    def overlap(self) -> float:
        return self.length[2][1]

    def update(self, block: RawBlock, side: int, delta: int) -> None:
        start, end = self.index[block.bbox[1]], self.index[block.bbox[3]]
        self._update(1, 0, len(self.edges)-1, start, end, side, delta)

    def _update(self, node: int, lo: int, hi: int, start: int, end: int,
                side: int, delta: int) -> None:
        if start <= lo and hi <= end:
            self.count[side][node] += delta
        else:
            mid = (lo + hi) // 2
            if start < mid:
                self._update(2*node, lo, mid, start, end, side, delta)
            if end > mid:
                self._update(2*node+1, mid, hi, start, end, side, delta)
        span = self.edges[hi] - self.edges[lo]
        for i in (0, 1):
            self.length[i][node] = (span if self.count[i][node] else
                0. if hi-lo == 1 else self.length[i][2*node] + self.length[i][2*node+1])
        if self.count[0][node]:
            self.length[2][node] = self.length[1][node]
        elif self.count[1][node]:
            self.length[2][node] = self.length[0][node]
        else:
            self.length[2][node] = (0. if hi-lo == 1 else
                self.length[2][2*node] + self.length[2][2*node+1])


def _gutter(blocks: list[RawBlock], width: float, height: float) -> tuple[float, float] | None:
    anchors = [b for b in blocks if b.kind == 'text' and b.text and b.text.strip()
               and MIN_ANCHOR_WIDTH * width <= b.bbox[2]-b.bbox[0] <= MAX_ANCHOR_WIDTH * width]
    if len(anchors) < 2*MIN_ANCHORS_PER_SIDE:
        return None
    lo, hi = CENTRAL_CUT_MIN*width, CENTRAL_CUT_MAX*width
    edges = sorted({v for b in anchors for v in (b.bbox[0], b.bbox[2]) if lo <= v <= hi} | {lo, hi})
    starts = sorted(anchors, key=lambda b: b.bbox[0])
    ends = sorted(anchors, key=lambda b: b.bbox[2])
    coverage = _VerticalCoverage(anchors)
    for block in starts:
        coverage.update(block, 1, 1)
    left = removed = 0
    best = None
    for start, end in zip(edges, edges[1:]):
        cut = start + (end-start)/2
        while removed < len(starts) and starts[removed].bbox[0] < cut:
            coverage.update(starts[removed], 1, -1)
            removed += 1
        while left < len(ends) and ends[left].bbox[2] <= cut:
            coverage.update(ends[left], 0, 1)
            left += 1
        right = len(starts) - removed
        balance = min(left, right)
        crossing = removed - left
        if balance < MIN_ANCHORS_PER_SIDE or crossing >= balance:
            continue
        gap = (ends[left-1].bbox[2], starts[removed].bbox[0])
        support = coverage.overlap
        if gap[1]-gap[0] < MIN_GUTTER_WIDTH*width or support < MIN_VERTICAL_SUPPORT*height:
            continue
        score = (balance-crossing, support, gap[1]-gap[0], -abs(cut-width/2))
        if best is None or score > best[0]:
            best = score, gap
    return best[1] if best else None


def _same_row(first: RawBlock, other: RawBlock) -> bool:
    h1, h2 = first.bbox[3]-first.bbox[1], other.bbox[3]-other.bbox[1]
    smaller = min(h1, h2)
    return (other.bbox[1]-first.bbox[1] <= ROW_TOP_TOLERANCE*smaller
            and max(h1, h2) <= ROW_MAX_HEIGHT_RATIO*smaller
            and first.kind == other.kind == 'text'
            and bool(first.text and first.text.strip() and other.text and other.text.strip()))


def _spatial(blocks: list[RawBlock]) -> tuple[int, ...]:
    """Provisional row ordering; never infer a baseline or join text."""
    ordered = sorted(blocks, key=lambda b: (b.bbox[1], b.bbox[0], b.ordinal))
    result = []
    start = 0
    while start < len(ordered):
        end = start+1
        while end < len(ordered) and _same_row(ordered[start], ordered[end]):
            end += 1
        if end == start+1:
            result.append(ordered[start].ordinal)
        else:
            row = ordered[start:end]
            by_x = sorted(row, key=lambda b: (b.bbox[0], b.ordinal))
            if all(a.bbox[2] <= b.bbox[0] for a, b in zip(by_x, by_x[1:])):
                row = by_x
            result.extend(b.ordinal for b in row)
        start = end
    return tuple(result)


def _partition(blocks: list[RawBlock], gutter: tuple[float, float]) -> tuple[tuple[LayoutRegion, ...], tuple[int, ...]]:
    cut = sum(gutter)/2
    # Merge barriers; disjoint sorted intervals permit binary search.
    intervals: list[tuple[float, float]] = []
    for y0, y1 in sorted((b.bbox[1], b.bbox[3]) for b in blocks if b.bbox[0] < cut < b.bbox[2]):
        if intervals and y0 <= intervals[-1][1]:
            intervals[-1] = intervals[-1][0], max(y1, intervals[-1][1])
        else:
            intervals.append((y0, y1))
    ends = [hi for _, hi in intervals]
    bands: list[list[RawBlock]] = [[] for _ in range(2*len(intervals)+1)]
    conflicts = []
    for block in blocks:
        y0, y1 = block.bbox[1], block.bbox[3]
        i = bisect_right(ends, y0)
        overlaps = i < len(intervals) and intervals[i][0] < y1
        if overlaps and i+1 < len(intervals) and intervals[i+1][0] < y1:
            conflicts.append(block.ordinal)
            continue
        bands[2*i+int(overlaps)].append(block)
    regions = []
    for i, band_blocks in enumerate(bands):
        if not band_blocks:
            continue
        if i % 2:
            regions.append(LayoutRegion('spanning', _spatial(band_blocks)))
            continue
        left = [b for b in band_blocks if b.bbox[2] <= cut]
        right = [b for b in band_blocks if b.bbox[2] > cut]
        if left:
            regions.append(LayoutRegion('left', _spatial(left)))
        if right:
            regions.append(LayoutRegion('right', _spatial(right)))
    return tuple(regions), tuple(conflicts)


def analyze_page(page: Page) -> PageLayout:
    """Keep raw ordinals untouched; return a conservative, transient layout."""
    if len({b.ordinal for b in page.blocks}) != len(page.blocks):
        raise ValueError('Duplicate raw block ordinal')
    width, height = _page_size(page)
    evidence, partial, unresolved = [], [], []
    invalid = outside = False
    for block in page.blocks:
        if not _valid(block):
            invalid = True
            unresolved.append(block.ordinal)
            continue
        x0, y0, x1, y1 = block.bbox
        if x1 <= 0 or y1 <= 0 or x0 >= width or y0 >= height:
            outside = True
            unresolved.append(block.ordinal)
            continue
        if (min(x0, y0) < -PAGE_EDGE_TOLERANCE_PT or
                x1 > width+PAGE_EDGE_TOLERANCE_PT or y1 > height+PAGE_EDGE_TOLERANCE_PT):
            outside = True
            partial.append(block)
        else:
            evidence.append(block)
    gutter = _gutter(evidence, width, height)
    warnings = ['READING_ORDER_PROVISIONAL'] if evidence or partial else []
    if invalid:
        warnings.append('INVALID_BLOCK_GEOMETRY')
    if outside:
        warnings.append('BLOCK_OUTSIDE_VISIBLE_PAGE')
    if gutter is None:
        regions = (LayoutRegion('undetermined', _spatial(evidence)),) if evidence else ()
        if evidence or partial:
            warnings.append('COLUMN_COUNT_UNDETERMINED')
    else:
        regions, conflicts = _partition(evidence, gutter)
        if conflicts:
            unresolved.extend(conflicts)
            warnings.append('MULTIPLE_SPANNING_REGIONS_UNCERTAIN')
        if any(r.kind == 'spanning' for r in regions):
            warnings.append('SPANNING_REGION_ORDER_UNCERTAIN')
    if partial:
        regions += (LayoutRegion('undetermined', _spatial(partial)),)
        warnings.append('PARTIAL_BLOCK_PLACEMENT_UNCERTAIN')
    return PageLayout(page.number, gutter, regions, tuple(unresolved), tuple(warnings))
