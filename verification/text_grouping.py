"""Audit-only physical grouping, not semantic reading order or text reconstruction."""
from dataclasses import dataclass
from math import isfinite, pi
from statistics import median
from typing import TYPE_CHECKING

from reader.geometry import BBox

if TYPE_CHECKING:
    from .text_candidate import Character

# Experimental, dimensionless tolerances relative to local font size.
BASELINE_TOLERANCE = .18
HORIZONTAL_GAP = 1.25
MIN_FONT_RATIO = .85
MIN_LINE_STEP = 1.05
MAX_LINE_STEP = 1.8
LEFT_ALIGNMENT_TOLERANCE = .65
MIN_OVERLAP_RATIO = .65


@dataclass(frozen=True)
class Line:
    indices: tuple[int, ...]  # x order, not PDF stream order
    bbox: BBox
    baseline: float
    font_size: float


@dataclass(frozen=True)
class TextBlock:
    lines: tuple[int, ...]  # references into Grouping.lines
    bbox: BBox


@dataclass(frozen=True)
class Grouping:
    lines: tuple[Line, ...]
    blocks: tuple[TextBlock, ...]
    generated: tuple[int, ...]
    unresolved: tuple[int, ...]


def bounds(boxes: list[BBox]) -> BBox:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def eligible(c: 'Character') -> bool:
    return (c.generated is False and c.bbox is not None and c.origin is not None
            and c.font_size is not None and c.font_size > 0
            and c.angle_rad is not None and min(abs(c.angle_rad), abs(c.angle_rad - 2*pi)) <= 0.01
            and all(map(isfinite, (*c.bbox, *c.origin, c.font_size)))
            and c.bbox[0] <= c.bbox[2] and c.bbox[1] <= c.bbox[3])


def make_line(chars: list['Character']) -> Line:
    return Line(tuple(c.index for c in chars), bounds([c.bbox for c in chars]),
                median(c.origin[1] for c in chars), median(c.font_size for c in chars))


def group_lines(chars: list['Character']) -> tuple[Line, ...]:
    # Fixed row anchor prevents transitive drift between distinct baselines.
    rows: list[list['Character']] = []
    for c in sorted(chars, key=lambda c: (c.origin[1], c.origin[0], c.index)):
        if not rows or c.origin[1] - rows[-1][0].origin[1] > BASELINE_TOLERANCE * min(c.font_size, rows[-1][0].font_size):
            rows.append([])
        rows[-1].append(c)
    lines = []
    for row in rows:
        fragment = []
        right = float('-inf')
        for c in sorted(row, key=lambda c: (c.origin[0], c.index)):
            # Large whitespace splits columns/cells rather than fabricating text.
            if fragment and c.bbox[0] - right > HORIZONTAL_GAP * min(c.font_size, fragment[-1].font_size):
                lines.append(make_line(fragment))
                fragment = []
                right = float('-inf')
            fragment.append(c)
            right = max(right, c.bbox[2])
        if fragment:
            lines.append(make_line(fragment))
    return tuple(sorted(lines, key=lambda line: (line.baseline, line.bbox[0], line.indices[0])))


def compatible(a: Line, b: Line) -> bool:
    size = max(a.font_size, b.font_size)
    overlap = min(a.bbox[2], b.bbox[2]) - max(a.bbox[0], b.bbox[0])
    width = min(a.bbox[2]-a.bbox[0], b.bbox[2]-b.bbox[0])
    return (min(a.font_size, b.font_size) >= MIN_FONT_RATIO * size
            and MIN_LINE_STEP * size <= b.baseline - a.baseline <= MAX_LINE_STEP * size
            and abs(a.bbox[0] - b.bbox[0]) <= LEFT_ALIGNMENT_TOLERANCE * size
            and width > 0 and overlap >= MIN_OVERLAP_RATIO * width)


def group_blocks(lines: tuple[Line, ...]) -> tuple[TextBlock, ...]:
    # Join only mutually unique adjacent candidates; ambiguous branches stay split.
    outgoing = [[] for _ in lines]
    incoming = [[] for _ in lines]
    max_size = max((line.font_size for line in lines), default=0)
    for i, a in enumerate(lines):
        for j in range(i+1, len(lines)):
            b = lines[j]
            if b.baseline - a.baseline > MAX_LINE_STEP * max_size:
                break
            if compatible(a, b):
                outgoing[i].append(j)
                incoming[j].append(i)
    links = {i: targets[0] for i, targets in enumerate(outgoing)
             if len(targets) == 1 and len(incoming[targets[0]]) == 1}
    used = set(links.values())
    blocks = []
    for i in range(len(lines)):
        if i in used:
            continue
        chain = [i]
        while chain[-1] in links:
            chain.append(links[chain[-1]])
        blocks.append(TextBlock(tuple(chain), bounds([lines[j].bbox for j in chain])))
    return tuple(blocks)


def group_characters(records: tuple['Character', ...]) -> Grouping:
    """Every record is assigned once; preserve source IDs even for mapping errors.

    Generated separators are kept separately. Small raised/lowered baselines
    remain independent fragments; no superscript meaning or logical text inferred.
    """
    if len({c.index for c in records}) != len(records):
        raise ValueError('Duplicate character index')
    chars, generated, unresolved = [], [], []
    for c in records:
        if c.generated is True:
            generated.append(c.index)
        elif eligible(c):
            chars.append(c)
        else:
            unresolved.append(c.index)
    lines = group_lines(chars)
    return Grouping(lines, group_blocks(lines), tuple(generated), tuple(unresolved))
