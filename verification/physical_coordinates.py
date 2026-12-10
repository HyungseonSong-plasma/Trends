"""Shared audit-only conversion to the existing unrotated physical page frame."""
from math import isfinite

from reader.geometry import BBox, checked_bbox


def physical_bbox(box: BBox, visible: BBox, unit: float) -> BBox:
    """PDF canvas -> unrotated visible page, top-left, physical points.

    Zero-area object boxes are permitted (e.g. spaces); never clip to the page.
    """
    l, b, r, t = box
    x, _, _, y = checked_bbox(visible)
    if not all(map(isfinite, box)) or l > r or b > t or not isfinite(unit) or unit <= 0:
        raise ValueError('Invalid object geometry or UserUnit')
    result = (l-x)*unit, (y-t)*unit, (r-x)*unit, (y-b)*unit
    if not all(map(isfinite, result)):
        raise ValueError('Non-finite physical bounds')
    return result


def physical_point(point: tuple[float, float], visible: BBox, unit: float) -> tuple[float, float]:
    """Map a canvas point into the same frame as physical_bbox."""
    x, y = point
    left, _, _, top = checked_bbox(visible)
    if not all(map(isfinite, (x, y, unit))) or unit <= 0:
        raise ValueError('Invalid point or UserUnit')
    result = (x-left)*unit, (top-y)*unit
    if not all(map(isfinite, result)):
        raise ValueError('Non-finite physical point')
    return result
