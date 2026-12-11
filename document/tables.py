"""Provisional table cell evidence; no numerical interpretation or OCR."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from math import isfinite
import re

from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence, _VerifiedEvidence

TABLE_VERSION = '0.1.0'
BBox = tuple[float, float, float, float]
FragmentRef = tuple[int, int, int]
GlyphRef = tuple[int, int, int, int]
_UNIT = re.compile(r'\s*[+-]?\d+(?:\.\d+)?\s*([A-Za-zµμΩ]+(?:/[A-Za-zµμΩ]+)?)\s*')


@dataclass(frozen=True)
class TableCell:
    row: int
    column: int
    fragment: FragmentRef
    bbox: BBox
    glyph_refs: tuple[GlyphRef, ...]
    native_text: str
    role: str = 'UNKNOWN'
    header: tuple[int, int] | None = None
    unit_text_candidate: str | None = None
    row_span: int | None = None
    column_span: int | None = None


@dataclass(frozen=True)
class TableSource:
    raw_run_id: str
    structure_run_id: str
    page: int
    region_index: int
    raw_sha256: str
    detail_sha256: str
    record_sha256: str
    bbox: BBox
    raw_ordinals: tuple[int, ...]
    caption_options: tuple[int, ...]
    representation: str
    shape: tuple[int, int] | None
    cells: tuple[TableCell, ...]
    unassigned_glyph_refs: tuple[GlyphRef, ...]
    status: str
    reason: str
    version: str = TABLE_VERSION


def _valid(box):
    return len(box) == 4 and all(map(isfinite, box)) and box[0] < box[2] and box[1] < box[3]


def _inside(box, glyph_box):
    x, y = (glyph_box[0]+glyph_box[2])/2, (glyph_box[1]+glyph_box[3])/2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _overlaps(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _native(detail):
    lines = defaultdict(list)
    invalid = []
    for bi, block in enumerate(detail['blocks']):
        for li, line in enumerate(block.get('lines', ())):
            for si, span in enumerate(line['spans']):
                for ci, glyph in enumerate(span['chars']):
                    ref = (bi, li, si, ci)
                    box = tuple(glyph['bbox'])
                    if not _valid(box) or not isinstance(glyph['c'], str):
                        invalid.append(ref)
                        continue
                    lines[bi, li].append((ref, glyph['c'], box))
    return lines, tuple(invalid)


def _cells(grid, fragments, lines):
    rows = grid['rows']
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        return None, (), 'NONRECTANGULAR_GRID'
    refs = [tuple(ref) for row in rows for ref in row]
    if len(refs) != len(set(refs)) or any(ref not in fragments or len(ref) != 3 for ref in refs):
        raise ValueError('Invalid table fragment reference')
    cells = []
    for ri, row in enumerate(rows):
        for ci, ref in enumerate(row):
            ref = tuple(ref)
            box = fragments[ref]
            if not _valid(box):
                raise ValueError('Invalid table fragment geometry')
            chosen = [(g, text) for g, text, b in lines[ref[:2]] if _inside(box, b)]
            text = ''.join(t for _, t in chosen)
            match = _UNIT.fullmatch(text)
            cells.append(TableCell(ri, ci, ref, box, tuple(g for g, _ in chosen), text,
                                   unit_text_candidate=match[1] if match else None))
    first = cells[:len(rows[0])]
    header = (len(rows) > 1 and all(c.native_text.strip() and not any(ch.isdigit() for ch in c.native_text) for c in first)
              and any(any(ch.isdigit() for ch in c.native_text) for c in cells[len(first):]))
    if header:
        cells = [replace(c, role='HEADER_CANDIDATE') if c.row == 0 else replace(c, header=(0,c.column)) for c in cells]
    return (len(rows), len(rows[0])), tuple(cells), 'GRID_FRAGMENT_CELLS'


def extract_tables(document: StructuredDocument, raw_pages: tuple[Page, ...],
                   configuration: dict, evidence: Evidence) -> tuple[TableSource, ...]:
    """Verify the stored evidence, preserve provisional cells and unsupported raster regions."""
    return _extract_verified(document, raw_pages, evidence.verify(document, raw_pages, configuration, _snapshot=True))


def _extract_verified(document, raw_pages, snapshot: _VerifiedEvidence):
    out = []
    for raw, record, sha in zip(raw_pages, snapshot.pages, snapshot.manifest['page_sha256'], strict=True):
        regions = [(i,r) for i,r in enumerate(record['semantic']['regions']) if r['kind']=='table']
        if not regions:
            continue
        blocks = {b.ordinal:b for b in raw.blocks}
        fragments = {tuple(f['source']):tuple(f['bbox']) for f in record['fragments']}
        lines, invalid = _native(record['detail'])
        for i, region in regions:
            box = tuple(region['bbox'])
            if not _valid(box):
                raise ValueError('Invalid table region geometry')
            ids = tuple(region['raw_ordinals'])
            raster = tuple(b.ordinal for b in raw.blocks if b.kind=='raster_image' and _valid(b.bbox) and _overlaps(box,b.bbox))
            grid = region['grid']
            cells = (); shape = None; missing = ()
            if grid is None:
                representation = 'RASTER' if any(blocks[j].kind=='raster_image' for j in ids) else 'UNKNOWN'
                status, reason = ('NEEDS_OCR','RASTER_SOURCE_ONLY') if representation=='RASTER' else ('INCOMPLETE','NO_FINE_GRID')
            else:
                representation = 'HYBRID_CANDIDATE' if raster else 'TEXT'
                shape, cells, reason = _cells(grid, fragments, lines)
                if tuple(grid['bbox']) != box or any(not (box[0] <= c.bbox[0] < c.bbox[2] <= box[2] and box[1] <= c.bbox[1] < c.bbox[3] <= box[3]) for c in cells):
                    raise ValueError('Table grid outside region')
                assigned = Counter(g for c in cells for g in c.glyph_refs)
                missing = tuple(g for line in lines.values() for g,t,b in line if t.strip() and _inside(box,b) and g not in assigned)
                invalid_lines = {g[:2] for g in invalid}
                incomplete = (shape is None or missing or raster or any(not c.native_text.strip() or c.fragment[:2] in invalid_lines for c in cells))
                overlap = any(a.row == b.row and a.bbox[2] > b.bbox[0]
                              for a, b in zip(cells, cells[1:]))
                if any(n>1 for n in assigned.values()) or overlap:
                    status, reason = 'AMBIGUOUS','COMPETING_CELL_ASSIGNMENT'
                elif incomplete:
                    status = 'INCOMPLETE'
                else:
                    status = 'PROVISIONAL'
                ids = tuple(sorted(set(ids+raster)))
            out.append(TableSource(document.raw_run_id,document.structure_run_id,raw.number,i,
                                   record['raw_sha256'],record['detail_sha256'],sha,box,ids,
                                   tuple(region['caption_options']),representation,shape,cells,missing,status,reason))
    # Overlapping semantic hypotheses cannot independently claim the same source glyph.
    counts = Counter((t.page,g) for t in out for c in t.cells for g in c.glyph_refs)
    return tuple(replace(t,status='AMBIGUOUS',reason='SHARED_GLYPH_ACROSS_TABLES')
                 if any(counts[t.page,g]>1 for c in t.cells for g in c.glyph_refs) else t for t in out)
