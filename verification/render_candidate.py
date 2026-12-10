"""Audit-only PDFium rendering in unrotated physical-point source coordinates."""
from contextlib import closing
from io import BytesIO
from math import ceil, floor, isfinite

import pypdfium2 as pdfium
from pypdfium2 import raw

from reader.geometry import BBox, render_clip


def render_png(page: pdfium.PdfPage, unit: float, *, dpi: int = 144,
               bbox: BBox | None = None) -> bytes:
    """Render a bounded region, allocating only the requested output bitmap.

    The caller must supply the verified PDF UserUnit. No page dictionary parsing
    or semantic region detection is done here. Form widgets are not initialized.
    """
    if type(dpi) is not int or not 72 <= dpi <= 300:
        raise ValueError('DPI must be an integer between 72 and 300')
    if not isfinite(unit) or unit <= 0:
        raise ValueError('Invalid UserUnit')
    w, h = page.get_size()
    w, h = w * unit, h * unit
    rotation = page.get_rotation()
    if rotation not in (0, 90, 180, 270):
        raise ValueError('Unsupported page rotation')
    clip = render_clip(bbox, (0, 0, w, h), rotation, dpi)
    scale = dpi / 72
    full_w, full_h = ceil(w * scale), ceil(h * scale)
    if max(full_w, full_h) > 2**31 - 1:
        raise ValueError('Page exceeds native renderer coordinate limit')
    left, top = floor(clip[0]*scale), floor(clip[1]*scale)
    right, bottom = ceil(clip[2]*scale), ceil(clip[3]*scale)
    width, height = right-left, bottom-top
    if width <= 0 or height <= 0 or width*height > 40_000_000:
        raise ValueError('Invalid or oversized pixel region')
    with closing(pdfium.PdfBitmap.new_native(width, height, raw.FPDFBitmap_BGR)) as bitmap:
        bitmap.fill_rect((255, 255, 255, 255), 0, 0, width, height)
        raw.FPDF_RenderPageBitmap(bitmap, page, -left, -top, full_w, full_h, 0,
                                  raw.FPDF_ANNOT)
        out = BytesIO()
        bitmap.to_pil().save(out, format='PNG', dpi=(dpi, dpi))
        return out.getvalue()
