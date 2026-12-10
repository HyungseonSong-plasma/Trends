"""Provisional source-preserving document tree, not the persistent document contract."""
from dataclasses import dataclass, replace
import re
from typing import Iterable

from core.contracts import Page, RawBlock
from document.contracts import ObjectType
from document.semantic import PageSemantics

HIERARCHY_VERSION = '0.1.0'
CONTINUATION_GAP = .7
ALIGNMENT_TOLERANCE = .5
_DECIMAL = re.compile(r'^(\d+(?:\.\d+)*)\.?\s+')
_ROMAN = re.compile(r'^([IVXLCDM]+)\.\s+')
_EQ_NUMBER = re.compile(r'\(\d+[a-z]?\)')


@dataclass(frozen=True)
class HierarchyNode:
    id: str
    page: int
    source_kind: str
    source_index: int
    kind: ObjectType
    parent: str | None
    ordinal: int
    reason: str


@dataclass(frozen=True)
class Continuation:
    page: int
    blocks: tuple[int, int]
    kind: ObjectType
    reason: str


@dataclass(frozen=True)
class DocumentHierarchy:
    nodes: tuple[HierarchyNode, ...]
    pages: tuple[PageSemantics, ...]
    continuations: tuple[Continuation, ...]
    order_status: str = 'PROVISIONAL'


def _section_key(text):
    match = _DECIMAL.match(text)
    if match:
        return ('decimal', *match[1].split('.'))
    match = _ROMAN.match(text)
    return ('roman', match[1]) if match else None


def _continuation(a: RawBlock, b: RawBlock, labels):
    x, y = a.bbox, b.bbox
    height = min(x[3]-x[1], y[3]-y[1])
    if a.kind != 'text' or b.kind != 'text' or height <= 0:
        return None
    first, second = (a.text or '').strip(), (b.text or '').strip()
    if not first or not second:
        return None
    ka, kb = labels[a.ordinal], labels[b.ordinal]
    if (ka in (ObjectType.UNKNOWN, ObjectType.EQUATION) and kb == ObjectType.UNKNOWN
            and _EQ_NUMBER.fullmatch(second) and any(c in first for c in '=∑∫≤≥')
            and x[2] <= y[0] and abs((x[1]+x[3])-(y[1]+y[3])) <= height):
        return ObjectType.EQUATION, 'same_row_math_and_number'
    if (ka in (ObjectType.PARAGRAPH, ObjectType.CAPTION) and kb in (ObjectType.PARAGRAPH, ObjectType.UNKNOWN)
            and first[-1] not in '.!?;:' and second[0].islower()
            and abs(x[0]-y[0]) <= ALIGNMENT_TOLERANCE*height
            and 0 <= y[1]-x[3] <= CONTINUATION_GAP*height):
        return ka, 'adjacent_unfinished_text'
    return None


def reconstruct_document(pages: Iterable[tuple[Page, PageSemantics]]) -> DocumentHierarchy:
    """Pairs must originate from the same page snapshot. All parents are provisional.

    Nodes reference rather than copy source data. Continuations never merge text.
    Sibling ordinals are deterministic serialization order, not verified reading order.
    """
    nodes = []
    snapshots = []
    continuations = []
    sections = []
    for expected, (page, semantic) in enumerate(pages, 1):
        layout = semantic.physical.segmentation.layout
        by_id = {b.ordinal: b for b in page.blocks}
        labels = {b.ordinal: b.kind for b in semantic.blocks}
        uncertain = {b.ordinal for b in semantic.blocks if b.reason == 'unresolved_geometry'}
        order = layout.reading_order
        if (page.number != expected or layout.page != expected or len(by_id) != len(page.blocks)
                or len(labels) != len(semantic.blocks) or labels.keys() != by_id.keys()
                or len(order)+len(layout.unresolved) != len(by_id)
                or set(order).intersection(layout.unresolved) or set(order+layout.unresolved) != by_id.keys()):
            raise ValueError('Page or source partition mismatch')
        snapshots.append(semantic)
        prefix = f'p{expected}:'
        placed = set(order)
        local = {}
        for i in order:
            kind = labels[i]
            if i in uncertain:
                local[i] = HierarchyNode(prefix+f'b{i}', expected, 'raw', i, kind, None, 0, 'unplaced_source')
                continue
            parent = sections[-1][1] if sections else None
            reason = 'provisional_section_context' if parent else 'document_root'
            if kind == ObjectType.SECTION:
                key = _section_key((by_id[i].text or '').strip())
                # Only explicit ancestor prefixes may nest; mixed numbering resets.
                while sections and (not key or sections[-1][0] != key[:-1]):
                    sections.pop()
                parent = sections[-1][1] if sections else None
                reason = 'explicit_number_prefix' if parent else 'section_root'
                sections.append((key, prefix+f'b{i}'))
            local[i] = HierarchyNode(prefix+f'b{i}', expected, 'raw', i, kind, parent, 0, reason)
        for i in sorted(set(by_id)-placed):
            local[i] = HierarchyNode(prefix+f'b{i}', expected, 'raw', i, labels[i], None, 0, 'unplaced_source')
        # Refuse ambiguous ownership even if a caller supplies conflicting hypotheses.
        owners = {}
        eligible = {}
        for j, region in enumerate(semantic.regions):
            if not set(region.raw_ordinals+region.caption_options).issubset(by_id):
                raise ValueError('Broken region source reference')
            if region.kind not in (ObjectType.TABLE, ObjectType.FIGURE) or len(region.caption_options) != 1:
                continue
            cap, = region.caption_options
            ids = region.raw_ordinals+(cap,)
            if (len(set(ids)) != len(ids) or not set(ids).issubset(placed-uncertain)
                    or labels[cap] != ObjectType.CAPTION
                    or any(labels[i] in (ObjectType.SECTION, ObjectType.CAPTION) for i in region.raw_ordinals)):
                continue
            eligible[j] = ids
            for i in ids:
                owners[i] = owners.get(i, 0)+1
        regions = []
        for j, region in enumerate(semantic.regions):
            rid = prefix+f'r{j}'
            ids = eligible.get(j, ())
            accepted = bool(ids) and all(owners[i] == 1 for i in ids)
            parent = local[ids[-1]].parent if accepted else None
            regions.append(HierarchyNode(rid, expected, 'region', j, region.kind, parent, 0,
                           'provisional_caption_context' if accepted else 'unresolved_region_ownership'))
            if accepted:
                for i in ids:
                    local[i] = replace(local[i], parent=rid, reason='caption_or_explicit_raw_reference')
        for region in layout.regions:
            for a, b in zip(region.block_ordinals, region.block_ordinals[1:]):
                if a in uncertain or b in uncertain:
                    continue
                if local[a].parent != local[b].parent:
                    # Caption continuation is a hypothesis, not a transfer of ownership.
                    parent = local[a].parent
                    if (labels[a] != ObjectType.CAPTION or parent is None
                            or not any(r.id == parent and r.parent == local[b].parent for r in regions)):
                        continue
                match = _continuation(by_id[a], by_id[b], labels)
                if match:
                    continuations.append(Continuation(expected, (a,b), *match))
        positions = {i: n for n, i in enumerate((*order, *sorted(layout.unresolved)))}
        # Serialize a linked region at its caption position; unknowns follow placed nodes.
        nodes.extend(sorted((*local.values(), *regions), key=lambda n: (
            positions[n.source_index] if n.source_kind == 'raw' else
            positions[eligible[n.source_index][-1]] if n.reason == 'provisional_caption_context' else len(positions),
            n.source_kind != 'region', n.source_index)))
    counts = {}
    result = []
    for node in nodes:
        ordinal = counts.get(node.parent, 0)
        result.append(replace(node, ordinal=ordinal))
        counts[node.parent] = ordinal+1
    return DocumentHierarchy(tuple(result), tuple(snapshots), tuple(continuations))
