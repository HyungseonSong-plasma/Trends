"""Audit-only PDFium text extraction; no product dependency or schema changes.

Character indices refer to PDFium's internal stream, not Python string offsets.
Generated separators and failed Unicode mappings are kept as evidence.
"""
from contextlib import closing
from ctypes import byref, c_double, c_int, create_string_buffer
from dataclasses import dataclass
from math import isfinite

import pypdfium2 as pdfium
from pypdfium2 import raw

from reader.geometry import BBox, checked_bbox
from .physical_coordinates import physical_bbox, physical_point


@dataclass(frozen=True)
class Character:
    index: int
    codepoint: int
    text: str | None
    generated: bool | None
    mapping_error: bool | None
    text_index: int | None
    bbox: BBox | None
    origin: tuple[float, float] | None
    font_size: float | None
    font_name: str | None
    font_flags: int | None
    angle_rad: float | None


def flag(value: int) -> bool | None:
    return bool(value) if value in (0, 1) else None


def font_info(textpage, index: int) -> tuple[str | None, int | None]:
    flags = c_int()
    size = raw.FPDFText_GetFontInfo(textpage, index, None, 0, byref(flags))
    if not size:
        return None, None
    buffer = create_string_buffer(size)
    if raw.FPDFText_GetFontInfo(textpage, index, buffer, size, byref(flags)) != size:
        return None, None
    return buffer.value.decode('utf-8', errors='replace'), flags.value


def extract_characters(page: pdfium.PdfPage, unit: float) -> tuple[Character, ...]:
    visible = checked_bbox(page.get_bbox())
    if not isfinite(unit) or unit <= 0:
        raise ValueError('Invalid UserUnit')
    result = []
    with closing(page.get_textpage()) as tp:
        for i in range(tp.count_chars()):
            cp = raw.FPDFText_GetUnicode(tp, i)
            text = chr(cp) if 0 < cp <= 0x10FFFF and not 0xD800 <= cp <= 0xDFFF else None
            generated = flag(raw.FPDFText_IsGenerated(tp, i))
            mapping_error = flag(raw.FPDFText_HasUnicodeMapError(tp, i))
            ti = raw.FPDFText_GetTextIndexFromCharIndex(tp, i)
            # Generated spacing is not evidence of a painted glyph.
            bbox = origin = font_size = font_name = font_flags = angle = None
            if generated is False:
                try:
                    bbox = physical_bbox(tp.get_charbox(i), visible, unit)
                except (ValueError, pdfium.PdfiumError):
                    pass  # missing geometry remains explicit, never invented
                x, y = c_double(), c_double()
                if raw.FPDFText_GetCharOrigin(tp, i, byref(x), byref(y)) and all(map(isfinite, (x.value, y.value))):
                    try:
                        origin = physical_point((x.value, y.value), visible, unit)
                    except ValueError:
                        pass  # unrepresentable coordinates remain unavailable
                size = raw.FPDFText_GetFontSize(tp, i)
                font_size = size*unit if isfinite(size) and size > 0 else None
                font_name, font_flags = font_info(tp, i)
                a = raw.FPDFText_GetCharAngle(tp, i)
                angle = a if isfinite(a) and a >= 0 else None
            result.append(Character(i, cp, text, generated, mapping_error, ti if ti >= 0 else None,
                                    bbox, origin, font_size, font_name, font_flags, angle))
    return tuple(result)
