"""Trusted-fixture graphics probe. No visibility or semantic classification claims."""
from ctypes import c_float, c_int
from dataclasses import dataclass
from math import isfinite

import pypdfium2 as pdfium
from pypdfium2 import raw

from reader.geometry import BBox, checked_bbox
from .physical_coordinates import physical_bbox, physical_point


@dataclass(frozen=True)
class PathPoint:
    kind: str
    point: tuple[float, float]
    closes: bool


@dataclass(frozen=True)
class Graphic:
    ordinal: int
    kind: str
    depth: int
    bbox: BBox | None
    active: bool | None
    pixel_size: tuple[int, int] | None = None
    points: tuple[PathPoint, ...] | None = None
    fill_mode: int | None = None
    stroke: bool | None = None
    issues: tuple[str, ...] = ()
    image_transform: tuple[float, float, float, float, float, float] | None = None


KINDS = {raw.FPDF_PAGEOBJ_IMAGE: 'raster_image', raw.FPDF_PAGEOBJ_PATH: 'vector_path',
         raw.FPDF_PAGEOBJ_SHADING: 'shading', raw.FPDF_PAGEOBJ_FORM: 'form'}
SEGMENTS = {raw.FPDF_SEGMENT_MOVETO: 'move', raw.FPDF_SEGMENT_LINETO: 'line',
            raw.FPDF_SEGMENT_BEZIERTO: 'bezier_point'}


def ancestor_matrix(obj):
    matrix = pdfium.PdfMatrix()
    parent = obj.container
    while parent is not None:
        matrix = matrix.multiply(parent.get_matrix())
        parent = parent.container
    return matrix


def path_points(obj, matrix, visible, unit):
    count = raw.FPDFPath_CountSegments(obj)
    if count < 0:
        raise ValueError('Invalid path segment count')
    result = []
    for index in range(count):
        segment = raw.FPDFPath_GetPathSegment(obj, index)
        x, y = c_float(), c_float()
        if not segment or not raw.FPDFPathSegment_GetPoint(segment, x, y):
            raise ValueError('Unavailable path segment')
        kind = SEGMENTS.get(raw.FPDFPathSegment_GetType(segment))
        if kind is None:
            raise ValueError('Unsupported path segment')
        point = physical_point(matrix.on_point(x.value, y.value), visible, unit)
        result.append(PathPoint(kind, point,
                                bool(raw.FPDFPathSegment_GetClose(segment))))
    return tuple(result)


def extract_graphics(page: pdfium.PdfPage, unit: float, max_depth: int = 15) -> tuple[Graphic, ...]:
    """Return occurrences, not unique resources. Bboxes are unclipped geometric bounds.

    Nested transformed path bounds are conservative enclosing rectangles. Image
    bounds use transformed corners. Form records expose recursion truncation.
    """
    visible = checked_bbox(page.get_bbox())
    if not isfinite(unit) or unit <= 0 or max_depth < 1:
        raise ValueError('Invalid UserUnit or recursion depth')
    result = []
    for ordinal, obj in enumerate(page.get_objects(max_depth=max_depth)):
        kind = KINDS.get(obj.type)
        if kind is None:
            continue
        issues = []
        bbox = size = points = fill = stroke = transform = None
        active_value = c_int()
        active = bool(active_value.value) if raw.FPDFPageObj_GetIsActive(obj, active_value) else None
        ancestors = None
        try:
            ancestors = ancestor_matrix(obj)
            if kind == 'raster_image':
                # Image-local unit square; full affine chain including enclosing forms.
                matrix = obj.get_matrix().multiply(ancestors)
                box = matrix.on_rect(0, 0, 1, 1)
                # Image-local top-left (u,v), x right / y down, normalized to [0,1].
                # PDF image placement uses bottom-left coordinates; flip v first.
                a, b, c, d, e, f = matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f
                x, y = physical_point((e+c, f+d), visible, unit)
                transform = (a*unit, -b*unit, -c*unit, d*unit, x, y)
                if not all(map(isfinite, transform)):
                    transform = None
                    issues.append('IMAGE_TRANSFORM_UNAVAILABLE')
            else:
                box = ancestors.on_rect(*obj.get_bounds())
            bbox = physical_bbox(box, visible, unit)
        except (ValueError, pdfium.PdfiumError):
            issues.append('BOUNDS_UNAVAILABLE')
        if kind == 'raster_image':
            if transform is None and 'IMAGE_TRANSFORM_UNAVAILABLE' not in issues:
                issues.append('IMAGE_TRANSFORM_UNAVAILABLE')
            try:
                size = obj.get_px_size()
            except pdfium.PdfiumError:
                issues.append('IMAGE_SIZE_UNAVAILABLE')
        elif kind == 'vector_path':
            try:
                if ancestors is None:
                    raise ValueError('Unavailable ancestor matrix')
                points = path_points(obj, obj.get_matrix().multiply(ancestors), visible, unit)
            except (ValueError, pdfium.PdfiumError):
                issues.append('PATH_POINTS_UNAVAILABLE')
            fill_mode, stroke_value = c_int(), c_int()
            if raw.FPDFPath_GetDrawMode(obj, fill_mode, stroke_value):
                fill, stroke = fill_mode.value, bool(stroke_value.value)
            else:
                issues.append('DRAW_MODE_UNAVAILABLE')
        elif kind == 'form' and obj.level == max_depth - 1:
            issues.append('FORM_DEPTH_LIMIT')
        result.append(Graphic(ordinal, kind, obj.level, bbox, active, size, points, fill, stroke, tuple(issues), transform))
    return tuple(result)
