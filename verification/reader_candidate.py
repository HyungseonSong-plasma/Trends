"""Integrated trusted-fixture reader, intentionally excluded from the product package.

This is not a production reader: the installed pypdf has known security issues.
RawBlock text is a physical fragment, not a reconstructed logical sentence.
"""
from contextlib import closing, contextmanager
from dataclasses import asdict
from importlib.metadata import version
from math import isclose
from pathlib import Path
from typing import Iterator, Mapping, Sequence, Any

import pypdfium2 as pdfium
from pypdf import PdfReader

from core.contracts import Document, Page, RawBlock, ReaderInfo
from reader.geometry import checked_bbox
from .graphics_candidate import extract_graphics
from .metadata_candidate import check_document, metadata, outline, page_geometry
from .render_candidate import render_png
from .text_candidate import Character, extract_characters
from .text_grouping import group_characters


def fragment_text(indices: Sequence[int], by_index: Mapping[int, Character]) -> str:
    """Preserve native generated whitespace only between adjacent fragment glyphs.

    Never infer a space across another painted glyph, a reversed stream index,
    or a generated line break. Physical grouping is not logical reading order.
    """
    pieces = []
    previous = None
    for index in indices:
        if previous is not None and index > previous + 1:
            gap = [by_index[i] for i in range(previous + 1, index)]
            if all(r.generated is True and r.text in (' ', '\t') for r in gap):
                pieces.extend(r.text for r in gap)
        pieces.append(by_index[index].text or '')
        previous = index
    return ''.join(pieces)


class CandidateReader:
    info = ReaderInfo('PDFReader', '0.4.1-candidate', 'PDFium + pypdf + Pillow',
                      f'PDFium={pdfium.PDFIUM_INFO}; pypdfium2={version("pypdfium2")}; '
                      f'pypdf={version("pypdf")}; Pillow={version("Pillow")}')

    def __init__(self, *, trusted_fixtures: bool, max_pages: int = 2000):
        if trusted_fixtures is not True:
            raise ValueError('Candidate is for explicitly trusted test fixtures only')
        if type(max_pages) is not int or max_pages < 1:
            raise ValueError('Expected positive integer page limit')
        self.max_pages = max_pages

    @contextmanager
    def _documents(self, path: Path):
        with Path(path).open('rb') as stream:
            syntax = PdfReader(stream)
            check_document(syntax, self.max_pages)
            with pdfium.PdfDocument(path) as document:
                if len(document) != len(syntax.pages):
                    raise ValueError('PDF engine page counts disagree')
                yield syntax, document

    def inspect(self, path: Path) -> Document:
        with self._documents(path) as (syntax, doc):
            return Document(len(doc), {
                'pdf_metadata': metadata(syntax), 'outline': outline(syntax),
                'coordinate_system': 'Unrotated visible-page top-left, physical points',
                'text_order': 'PDFium native page stream; blocks are physical groups, not semantic order',
                'max_pages': self.max_pages,
                'layout_format': 'physical-layout-candidate-1',
            }, ('REPAIR_STATUS_UNAVAILABLE', 'TRUSTED_FIXTURE_CANDIDATE'))

    @staticmethod
    def _page_geometry(syntax_page, page):
        geometry = page_geometry(syntax_page)
        unit = float(syntax_page.user_unit)
        if page.get_rotation() != geometry.rotation or not all(
            isclose(a*unit, b, rel_tol=1e-6, abs_tol=0.001)
            for a, b in zip(page.get_size(), geometry.rendered_rect[2:])
        ):
            raise ValueError('PDF engines disagree on visible page geometry')
        return geometry, unit

    def pages(self, path: Path) -> Iterator[Page]:
        with self._documents(path) as (syntax, doc):
            for n in range(len(doc)):
                with closing(doc[n]) as page:
                    geometry, unit = self._page_geometry(syntax.pages[n], page)
                    records = extract_characters(page, unit)
                    grouping = group_characters(records)
                    graphics = extract_graphics(page, unit)
                blocks, warnings = [], ['PHYSICAL_GROUPING_UNVERIFIED']
                by_index = {record.index: record for record in records}
                def add(kind: str, box, text: str | None = None,
                        attributes: dict[str, Any] | None = None) -> None:
                    # Preserve geometry exactly; do not fabricate or clip a source location.
                    # Invalid physical boxes cannot become RawBlocks; the detailed layout
                    # retains the original records and the page carries an explicit warning.
                    try:
                        box = checked_bbox(box) if box is not None else None
                    except ValueError:
                        box = None
                    if box is None:
                        warnings.append('RAW_BLOCK_GEOMETRY_UNAVAILABLE')
                        return
                    blocks.append(RawBlock(len(blocks), kind, box, text, attributes))
                for block in grouping.blocks:
                    lines = [grouping.lines[i] for i in block.lines]
                    add('text', block.bbox, '\n'.join(fragment_text(line.indices, by_index) for line in lines), {
                        'character_indices': [i for line in lines for i in line.indices],
                        'text_order': 'physical-fragment',
                    })
                for i in grouping.unresolved:
                    record = by_index[i]
                    add('text', record.bbox, record.text, {'character_indices': [i], 'unresolved': True})
                for graphic in graphics:
                    if graphic.kind == 'raster_image':
                        attrs = {'graphic_ordinal': graphic.ordinal, 'issues': list(graphic.issues)}
                        if graphic.pixel_size is not None:
                            attrs.update(zip(('width', 'height'), graphic.pixel_size))
                        if graphic.image_transform is not None:
                            attrs['transform'] = list(graphic.image_transform)
                        add(graphic.kind, graphic.bbox, attributes=attrs)
                if grouping.unresolved:
                    warnings.append(f'UNRESOLVED_CHARACTERS:{len(grouping.unresolved)}')
                if any(r.mapping_error is True for r in records):
                    warnings.append('UNICODE_MAPPING_ERRORS')
                if any(r.text is None for r in records):
                    warnings.append('UNICODE_VALUE_UNAVAILABLE')
                if any(g.kind == 'raster_image' and g.image_transform is None for g in graphics):
                    warnings.append('IMAGE_TRANSFORM_UNAVAILABLE')
                if not records:
                    warnings.append('NO_TEXT_LAYER')
                text = ''.join(r.text or '' for r in records)
                yield Page(n+1, text, geometry, tuple(blocks), tuple(dict.fromkeys(warnings)))

    @contextmanager
    def _single_page(self, path, page):
        with self._documents(path) as (syntax, doc):
            if type(page) is not int or not 1 <= page <= len(doc):
                raise ValueError('Page out of range')
            with closing(doc[page-1]) as p:
                geometry, unit = self._page_geometry(syntax.pages[page-1], p)
                yield p, geometry, unit

    def render(self, path: Path, page: int, *, dpi: int = 144, bbox=None) -> bytes:
        with self._single_page(path, page) as (p, _, unit):
            return render_png(p, unit, dpi=dpi, bbox=bbox)

    def detailed_layout(self, path: Path, page: int) -> dict:
        with self._single_page(path, page) as (p, geometry, unit):
            records = extract_characters(p, unit)
            return {'format': 'physical-layout-candidate-1', 'page': page,
                    'geometry': asdict(geometry), 'characters': [asdict(r) for r in records],
                    'grouping': asdict(group_characters(records)),
                    'graphics': [asdict(g) for g in extract_graphics(p, unit)]}
