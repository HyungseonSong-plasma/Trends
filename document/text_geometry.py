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
    rows: tuple[tuple[SourceRef, ...], ...]


def _valid(box):
    return len(box) == 4 and all(map(isfinite, box)) and box[0] < box[2] and box[1] < box[3]


def _bounds(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _center(box):
    return (box[0]+box[2])/2, (box[1]+box[3])/2


def _x_alignments(fragment):
    x0, _, x1, _ = fragment.bbox
    return x0, (x0+x1)/2, x1


def _height(box):
    return box[3]-box[1]


def detect_text_grids(fragments: tuple[TextFragment, ...], width: float, *,
                      generalized: bool = False) -> tuple[TextGrid, ...]:
    """Default: original center pairs. Opt-in: consistent left/center/right, wider rows."""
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
        for track, modes in tracks:
            last = track[-1]
            if y-max(_center(f.bbox)[1] for f in last) > MAX_ROW_DISTANCE * max(_height(f.bbox) for f in last):
                finished.append((track, modes))
            else:
                active.append((track, modes))
        tracks = active
        used = set()
        pairs = []
        run = [row[0]]
        for a, b in zip(row, row[1:]):
            if b.bbox[0]-a.bbox[2] < MIN_PAIR_GAP * min(_height(a.bbox), _height(b.bbox)):
                if generalized and len(run) > 2:
                    pairs.append(tuple(run))
                run = [b]
                continue
            run.append(b)
            pairs.append((a, b))
        if generalized and len(run) > 2:
            pairs.append(tuple(run))
        for pair in pairs:
            if pair[-1].bbox[2]-pair[0].bbox[0] > MAX_PAIR_WIDTH*width:
                continue
            matches = []
            for i, (track, modes) in enumerate(tracks):
                if i in used or len(track[-1]) != len(pair):
                    continue
                last = track[-1]
                support = (*last, *pair, *track[0]) if generalized else (*last, *pair)
                tolerance = CENTER_TOLERANCE * min(_height(f.bbox) for f in support)
                next_modes = []
                distances = []
                for first, prev, current, allowed in zip(track[0], last, pair, modes):
                    previous = [abs(x-y) for x,y in zip(_x_alignments(current), _x_alignments(prev))]
                    errors = [max(d, abs(x-z)) for d,x,z in
                              zip(previous, _x_alignments(current), _x_alignments(first))]
                    valid = tuple(m for m in allowed if errors[m] <= tolerance)
                    next_modes.append(valid)
                    if valid:
                        distances.append(min((errors if generalized else previous)[m] for m in valid))
                if all(next_modes):
                    matches.append((max(distances), i, tuple(next_modes)))
            if matches:
                _, i, modes = min(matches)
                tracks[i][0].append(pair)
                tracks[i] = (tracks[i][0], modes)
            else:
                i = len(tracks)
                tracks.append(([pair], ((0, 1, 2) if generalized else (1,),)*len(pair)))
            used.add(i)
    return tuple(TextGrid(_bounds([f.bbox for pair in t for f in pair]),
                          tuple(tuple(f.source for f in pair) for pair in t))
                 for t, _ in finished + tracks if len(t) >= MIN_ROWS)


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
