"""PDF syntax extraction only; no semantic classification or persistent images."""
from pathlib import Path
from math import isfinite
from statistics import median
from typing import Iterator
import pymupdf
from core.contracts import Document, Page, PageGeometry, RawBlock, ReaderInfo, TextFragment
from .geometry import render_clip

class PDFReader:
    info = ReaderInfo('PDFReader', '0.3.2', 'PyMuPDF', pymupdf.VersionBind)
    def __init__(self, max_pages: int = 2000):
        self.max_pages = max_pages

    def _check(self, doc):
        if not doc.is_pdf or doc.needs_pass or not 0 < len(doc) <= self.max_pages:
            raise ValueError('Expected a nonempty unlocked PDF within page limit')

    def inspect(self, path: Path) -> Document:
        with pymupdf.open(path) as doc:
            self._check(doc)
            return Document(len(doc), {'pdf_metadata': doc.metadata, 'outline': doc.get_toc(),
                'coordinate_system': 'Unrotated PyMuPDF coordinates, points, top-left origin',
                'text_order': 'Native extraction order; semantic reading order not guaranteed',
                'max_pages': self.max_pages}, ('PDF_REPAIRED',) if doc.is_repaired else ())

    @staticmethod
    def _raw_page(page):
        text = page.get_text('text', sort=False)
        blocks = []
        # Text blocks without image bytes; image occurrences independently located.
        for item in page.get_text('blocks', flags=pymupdf.TEXTFLAGS_BLOCKS & ~pymupdf.TEXT_PRESERVE_IMAGES, sort=False):
            blocks.append(RawBlock(len(blocks), 'text', tuple(item[:4]), item[4]))
        for item in page.get_image_info():
            blocks.append(RawBlock(len(blocks), 'raster_image', tuple(item['bbox']), attributes={
                'width': item['width'], 'height': item['height'], 'transform': list(item['transform'])}))
        return Page(page.number+1, text, PageGeometry(page.rotation, tuple(page.mediabox),
            tuple(page.cropbox), tuple(page.rect)), tuple(blocks),
            () if text.strip() else ('NO_TEXT_LAYER',))

    @staticmethod
    def _detail(page):
        return page.get_text('rawdict', flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES, sort=False)

    def pages(self, path: Path) -> Iterator[Page]:
        with pymupdf.open(path) as doc:
            self._check(doc)
            for page in doc:
                yield self._raw_page(page)

    def pages_with_detail(self, path: Path) -> Iterator[tuple[Page, dict]]:
        """One document open; preserve the legacy raw and detail extraction flags."""
        with pymupdf.open(path) as doc:
            self._check(doc)
            for page in doc:
                yield self._raw_page(page), self._detail(page)

    def render(self, path: Path, page: int, *, dpi: int = 144, bbox=None) -> bytes:
        if not 72 <= dpi <= 300:
            raise ValueError('DPI must be between 72 and 300')
        with pymupdf.open(path) as doc:
            self._check(doc)
            if not 1 <= page <= len(doc):
                raise ValueError('Page out of range')
            p = doc[page-1]
            clip = render_clip(bbox, tuple(p.rect), p.rotation, dpi)
            return p.get_pixmap(dpi=dpi, clip=clip, alpha=False).tobytes('png')

    def detailed_layout(self, path: Path, page: int) -> dict:
        with pymupdf.open(path) as doc:
            self._check(doc)
            if not 1 <= page <= len(doc):
                raise ValueError('Page out of range')
            return self._detail(doc[page-1])


GAP_HEIGHT = 1.5


def horizontal_fragments(detail: dict) -> tuple[TextFragment, ...]:
    """Adapt legacy rawdict; references are local to this exact detail snapshot."""
    result = []
    for bi, block in enumerate(detail['blocks']):
        for li, line in enumerate(block.get('lines', ())):
            dx, dy = line['dir']
            if dx <= 0 or abs(dy) > .01 or line['wmode'] != 0:
                continue
            boxes = [tuple(c['bbox']) for span in line['spans'] for c in span['chars']
                     if c['c'].strip() and all(map(isfinite, c['bbox']))
                     and c['bbox'][0] < c['bbox'][2] and c['bbox'][1] < c['bbox'][3]]
            if not boxes:
                continue
            boxes.sort()
            gap = GAP_HEIGHT * median(b[3]-b[1] for b in boxes)
            groups = [[boxes[0]]]
            right = boxes[0][2]
            for box in boxes[1:]:
                if box[0]-right > gap:
                    groups.append([])
                    right = box[2]
                groups[-1].append(box)
                right = max(right, box[2])
            for i, group in enumerate(groups):
                box = (min(b[0] for b in group), min(b[1] for b in group),
                       max(b[2] for b in group), max(b[3] for b in group))
                result.append(TextFragment((bi, li, i), box))
    return tuple(result)
