"""Aggregate source hypotheses; cross-kind reference overlap is not a semantic verdict."""
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence, digest
from document.equations import EquationSource, _extract_verified as _extract_equations
from document.tables import TableSource, _extract_verified as _extract_tables
from document.figures import FigureSource, _extract_verified as _extract_figures

SCIENTIFIC_OBJECT_VERSION = '0.1.0'
ObjectKind = Literal['equation', 'table', 'figure']
ReferenceKind = Literal['raw_block', 'native_glyph']


@dataclass(frozen=True, order=True)
class SourceOwner:
    kind: ObjectKind
    index: int


@dataclass(frozen=True)
class SourceOverlap:
    page: int
    reference_kind: ReferenceKind
    reference: tuple[int, ...]
    owners: tuple[SourceOwner, ...]


@dataclass(frozen=True)
class ScientificObjectSources:
    raw_run_id: str
    structure_run_id: str
    evidence_manifest_sha256: str
    equations: tuple[EquationSource, ...]
    tables: tuple[TableSource, ...]
    figures: tuple[FigureSource, ...]
    overlaps: tuple[SourceOverlap, ...]
    version: str = SCIENTIFIC_OBJECT_VERSION


def _overlaps(equations, tables, figures) -> tuple[SourceOverlap, ...]:
    claims = defaultdict(set)

    def add(owner, page, blocks, glyphs):
        for ordinal in blocks:
            claims[page, 'raw_block', (ordinal,)].add(owner)
        for ref in glyphs:
            claims[page, 'native_glyph', ref].add(owner)

    for i, item in enumerate(equations):
        add(SourceOwner('equation', i), item.page,
            (p.raw_ordinal for p in item.parts),
            (g.ref for p in item.parts for g in p.glyphs))
    for i, item in enumerate(tables):
        add(SourceOwner('table', i), item.page,
            (*item.raw_ordinals, *item.caption_options),
            (g for cell in item.cells for g in cell.glyph_refs))
    for i, item in enumerate(figures):
        add(SourceOwner('figure', i), item.page,
            (*item.image_ordinals, *(c.raw_ordinal for c in item.captions)),
            (g for part in (*item.captions, *item.figure_text) for g in part.glyph_refs))

    return tuple(SourceOverlap(page, space, ref, tuple(sorted(owners)))
                 for (page, space, ref), owners in sorted(claims.items())
                 if len({owner.kind for owner in owners}) > 1)


def extract_scientific_objects(document: StructuredDocument,
                               raw_pages: tuple[Page, ...],
                               configuration: dict,
                               evidence: Evidence) -> ScientificObjectSources:
    """Preserve each extractor result and expose cross-kind source reuse."""
    if len({p.number for p in raw_pages}) != len(raw_pages):
        raise ValueError('Duplicate source page number')
    snapshot = evidence.verify(document, raw_pages, configuration, _snapshot=True)
    equations = _extract_equations(document, raw_pages, snapshot)
    tables = _extract_tables(document, raw_pages, snapshot)
    figures = _extract_figures(document, raw_pages, snapshot)
    return ScientificObjectSources(
        document.raw_run_id, document.structure_run_id, digest(evidence.manifest),
        equations, tables, figures, _overlaps(equations, tables, figures))
