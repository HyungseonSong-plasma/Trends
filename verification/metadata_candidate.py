"""Audit-only candidate. Run on trusted fixtures, not untrusted PDFs.

No product imports of pypdf; no runtime adoption pending security review.
"""
from math import isfinite

from pypdf import PdfReader, PageObject
from pypdf.generic import Destination

from core.contracts import PageGeometry
from reader.geometry import checked_bbox, intersection


METADATA_KEYS = {
    'title': '/Title', 'author': '/Author', 'subject': '/Subject',
    'keywords': '/Keywords', 'creator': '/Creator', 'producer': '/Producer',
    'creationDate': '/CreationDate', 'modDate': '/ModDate', 'trapped': '/Trapped',
}


def metadata(reader: PdfReader) -> dict[str, str | None]:
    """Keep PDF Info strings verbatim; distinguish missing and undecodable data."""
    info = reader.metadata or {}
    result = {}
    for name, key in METADATA_KEYS.items():
        value = info.get(key, '')
        result[name] = str(value) if isinstance(value, str) else None
    result['format'] = reader.pdf_header.lstrip('%').replace('-', ' ', 1)
    result['encryption'] = None  # candidate accepts unencrypted documents only
    return result


def outline(reader: PdfReader) -> list[list[int | str]]:
    """Flatten native outline in order, keeping depth and one-based destinations."""
    def walk(items, level):
        for item in items:
            if isinstance(item, list):
                yield from walk(item, level + 1)
            elif isinstance(item, Destination):
                index = reader.get_destination_page_number(item)
                yield [level, item.title, index + 1 if index is not None and index >= 0 else -1]
            else:
                raise ValueError('Unsupported outline item')
    return list(walk(reader.outline, 1))


def page_geometry(page: PageObject) -> PageGeometry:
    """Preserve legacy PageGeometry box frames; scale visible rect to points.

    Media/crop boxes are unscaled native units, including for UserUnit != 1,
    matching the existing serialized data. Do not use them as physical bboxes.
    """
    media = checked_bbox(page.mediabox)
    crop = checked_bbox(page.cropbox)
    visible = intersection(media, crop)
    unit = float(page.user_unit)
    rotation = page.rotation % 360
    if visible is None or not isfinite(unit) or unit <= 0 or rotation not in (0, 90, 180, 270):
        raise ValueError('Unsupported PDF page geometry')
    width = (visible[2] - visible[0]) * unit
    height = (visible[3] - visible[1]) * unit
    if rotation in (90, 270):
        width, height = height, width
    rendered = checked_bbox((0, 0, width, height))
    top_crop = (crop[0], media[3] - crop[3], crop[2], media[3] - crop[1])
    return PageGeometry(rotation, media, top_crop, rendered)


def check_document(reader: PdfReader, max_pages: int = 2000) -> None:
    if reader.is_encrypted or not reader.pdf_header.startswith('%PDF-'):
        raise ValueError('Expected an unencrypted PDF')
    if not 0 < len(reader.pages) <= max_pages:
        raise ValueError('Expected a nonempty PDF within page limit')
