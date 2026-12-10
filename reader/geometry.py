"""Engine-independent operations in top-left, y-down page coordinates."""
from math import isfinite
from typing import Iterable

BBox = tuple[float, float, float, float]


def checked_bbox(values: Iterable[float]) -> BBox:
    """Return a finite, nonempty rectangle; never silently reorder its edges."""
    x0, y0, x1, y1 = map(float, values)
    if not all(map(isfinite, (x0, y0, x1, y1))) or x0 >= x1 or y0 >= y1:
        raise ValueError('Invalid bounding box')
    return x0, y0, x1, y1


def intersection(a: BBox, b: BBox) -> BBox | None:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    return (x0, y0, x1, y1) if x0 < x1 and y0 < y1 else None


def area(bbox: BBox) -> float:
    return (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])


def rotate_bbox(bbox: BBox, width: float, height: float, rotation: int) -> BBox:
    """Rotate an unrotated visible-page rectangle clockwise about page bounds."""
    x0, y0, x1, y1 = checked_bbox(bbox)
    if not (isfinite(width) and isfinite(height) and width > 0 and height > 0):
        raise ValueError('Invalid page dimensions')
    if rotation == 0:
        return x0, y0, x1, y1
    if rotation == 90:
        return height - y1, x0, height - y0, x1
    if rotation == 180:
        return width - x1, height - y1, width - x0, height - y0
    if rotation == 270:
        return y0, width - x1, y1, width - x0
    raise ValueError('Unsupported page rotation')


def render_clip(
    bbox: Iterable[float] | None, rendered_rect: BBox, rotation: int, dpi: int
) -> BBox:
    """Rotate physical-point coordinates using the effective visible page bounds."""
    bounds = checked_bbox(rendered_rect)
    if bbox is None:
        clip = bounds
    else:
        width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
        if rotation in (90, 270):
            width, height = height, width
        clip = intersection(rotate_bbox(checked_bbox(bbox), width, height, rotation), bounds)
    if clip is None or area(clip) * (dpi / 72) ** 2 > 40_000_000:
        raise ValueError('Invalid or oversized render area')
    return clip
