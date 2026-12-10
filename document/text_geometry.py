"""Page-wide geometric hypotheses; no semantic table or raw partition changes."""
from dataclasses import dataclass
from math import isfinite
from core.contracts import TextFragment
from document.layout import (MIN_ANCHOR_WIDTH, MAX_ANCHOR_WIDTH, MIN_ANCHORS_PER_SIDE,
                             MIN_GUTTER_WIDTH, MIN_VERTICAL_SUPPORT)

BBox = tuple[float, float, float, float]
SourceRef = tuple[int, int, int]
MIN_PAIR_GAP = .5
MAX_PAIR_WIDTH = .65
CENTER_TOLERANCE = .5
MAX_ROW_DISTANCE = 2.5
MIN_ROWS = 3


@dataclass(frozen=True)
class TextGrid:
    bbox: BBox
    rows: tuple[tuple[SourceRef, SourceRef], ...]


def _valid(box):
    return len(box) == 4 and all(map(isfinite, box)) and box[0] < box[2] and box[1] < box[3]


def _bounds(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _center(box):
    return (box[0]+box[2])/2, (box[1]+box[3])/2


def _height(box):
    return box[3]-box[1]


def detect_text_grids(fragments: tuple[TextFragment, ...], width: float) -> tuple[TextGrid, ...]:
    """Pair adjacent row fragments, then track vertically repeated center alignment."""
    if not isfinite(width) or width <= 0:
        raise ValueError('Invalid page width')
    if len({f.source for f in fragments}) != len(fragments):
        raise ValueError('Duplicate fragment reference')
    ordered = sorted((f for f in fragments if _valid(f.bbox) and 0 <= f.bbox[0] < f.bbox[2] <= width),
                     key=lambda f: (_center(f.bbox)[1], f.bbox[0], f.source))
    rows = []
    for f in ordered:
        if rows and abs(_center(f.bbox)[1]-_center(rows[-1][0].bbox)[1]) <= CENTER_TOLERANCE * min(_height(f.bbox), _height(rows[-1][0].bbox)):
            rows[-1].append(f)
        else:
            rows.append([f])
    tracks = []
    finished = []
    for row in rows:
        row.sort(key=lambda f: (f.bbox[0], f.source))
        y = min(_center(f.bbox)[1] for f in row)
        active = []
        for track in tracks:
            last = track[-1]
            if y-max(_center(f.bbox)[1] for f in last) > MAX_ROW_DISTANCE * max(_height(f.bbox) for f in last):
                finished.append(track)
            else:
                active.append(track)
        tracks = active
        used = set()
        for a, b in zip(row, row[1:]):
            if b.bbox[0]-a.bbox[2] < MIN_PAIR_GAP * min(_height(a.bbox), _height(b.bbox)) or b.bbox[2]-a.bbox[0] > MAX_PAIR_WIDTH*width:
                continue
            pair = (a, b)
            matches = []
            for i, track in enumerate(tracks):
                if i in used:
                    continue
                last = track[-1]
                tolerance = CENTER_TOLERANCE * min(_height(f.bbox) for f in (*last, *pair))
                distance = max(abs(_center(f.bbox)[0]-_center(g.bbox)[0]) for f, g in zip(last, pair))
                anchor_distance = max(abs(_center(f.bbox)[0]-_center(g.bbox)[0]) for f, g in zip(track[0], pair))
                if distance <= tolerance and anchor_distance <= tolerance:
                    matches.append((distance, i))
            if matches:
                _, i = min(matches)
                tracks[i].append(pair)
            else:
                i = len(tracks)
                tracks.append([pair])
            used.add(i)
    return tuple(TextGrid(_bounds([f.bbox for pair in t for f in pair]),
                          tuple((a.source, b.source) for a, b in t))
                 for t in finished + tracks if len(t) >= MIN_ROWS)


def _union(intervals):
    merged = []
    for lo, hi in sorted(intervals):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
        else:
            merged.append((lo, hi))
    return merged


def central_gutter(fragments: tuple[TextFragment, ...], width: float, height: float) -> BBox | None:
    """Supplemental midpoint evidence, not a replacement for PageLayout.gutter."""
    if not all(map(isfinite, (width, height))) or min(width, height) <= 0:
        raise ValueError('Invalid page dimensions')
    boxes = [f.bbox for f in fragments if _valid(f.bbox) and
             0 <= f.bbox[0] < f.bbox[2] <= width and 0 <= f.bbox[1] < f.bbox[3] <= height
             and MIN_ANCHOR_WIDTH * width <= f.bbox[2]-f.bbox[0] <= MAX_ANCHOR_WIDTH * width]
    left = [b for b in boxes if b[2] <= width/2]
    right = [b for b in boxes if b[0] >= width/2]
    if min(len(left), len(right)) < MIN_ANCHORS_PER_SIDE or len(boxes)-len(left)-len(right) >= min(len(left), len(right)):
        return None
    x0, x1 = max(b[2] for b in left), min(b[0] for b in right)
    if x1-x0 < MIN_GUTTER_WIDTH*width:
        return None
    a = _union((b[1], b[3]) for b in left)
    b = _union((b[1], b[3]) for b in right)
    i = j = 0
    overlap = 0.
    lo = height
    hi = 0.
    while i < len(a) and j < len(b):
        start, end = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if start < end:
            overlap += end-start
            lo, hi = min(lo, start), max(hi, end)
        if a[i][1] <= b[j][1]:
            i += 1
        else:
            j += 1
    return (x0, lo, x1, hi) if overlap >= MIN_VERTICAL_SUPPORT*height else None
