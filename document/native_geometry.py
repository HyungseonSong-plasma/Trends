"""Shared native geometry primitives for document extraction.

Coordinates and source references remain in the original detail snapshot frame.
No reader engine, coordinate conversion, inference, or validity policy for origin.
"""
from math import isfinite

BBox = tuple[float, float, float, float]
GlyphRef = tuple[int, int, int, int]


def valid_bbox(box):
    return len(box) == 4 and all(map(isfinite, box)) and box[0] < box[2] and box[1] < box[3]


def center_inside(box, glyph_box):
    x, y = (glyph_box[0]+glyph_box[2])/2, (glyph_box[1]+glyph_box[3])/2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def contains_bbox(outer, inner):
    return (outer[0] <= inner[0] < inner[2] <= outer[2] and
            outer[1] <= inner[1] < inner[3] <= outer[3])


def bounding_union(boxes):
    # Callers supply a nonempty, already materialized sequence.
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _chars(line_id, line):
    bi,li = line_id
    for si, span in enumerate(line['spans']):
        for ci, char in enumerate(span['chars']):
            yield (bi,li,si,ci), char, tuple(char['bbox'])


def native_lines(detail):
    """Yield line identities and lazy glyph iterators; include empty lines."""
    for bi, block in enumerate(detail['blocks']):
        for li, line in enumerate(block.get('lines', ())):
            yield (bi,li), _chars((bi,li), line)
