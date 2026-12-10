"""Opt-in projection of the provisional hierarchy onto the existing contract."""
from collections import Counter
from dataclasses import asdict
from math import isfinite
from typing import Iterable

from core.contracts import Page, TextFragment
from document.contracts import DOCUMENT_CONTRACT_VERSION, DocumentObject, SourceLocation, StructuredDocument
from document.evidence import Evidence, canonical, digest, raw_digest
from document.hierarchy import HIERARCHY_VERSION, reconstruct_document
from document.layout import LAYOUT_VERSION
from document.objects import OBJECT_VERSION
from document.regions import REGION_VERSION
from document.semantic import SEMANTIC_VERSION, classify_page
from document.validation import ValidationIssue


class IntegratedParser:
    name = 'IntegratedParser'
    version = '0.1.0'

    def configuration(self) -> dict:
        return {'layout': LAYOUT_VERSION, 'regions': REGION_VERSION, 'objects': OBJECT_VERSION,
                'semantic': SEMANTIC_VERSION, 'hierarchy': HIERARCHY_VERSION,
                'order': 'PROVISIONAL', 'evidence_schema': '1.0', 'projection': 'valid-source-only'}

    def parse(self, run: str, raw_run: str, stored: tuple[Page, ...],
              inputs: Iterable[tuple[Page, dict, tuple[TextFragment, ...]]]):
        pairs, records = [], []
        for raw, (page, detail, fragments) in zip(stored, inputs, strict=True):
            raw_sha = raw_digest(raw)
            if raw_sha != raw_digest(page):
                raise ValueError('Re-extracted raw snapshot differs from stored run')
            detail_sha = digest(canonical(detail))
            semantic = classify_page(raw, fragments, detail_sha256=detail_sha)
            pairs.append((raw, semantic))
            records.append(canonical({'page': raw.number, 'raw_sha256': raw_sha,
                                      'detail_sha256': detail_sha, 'detail': detail,
                                      'fragments': [asdict(f) for f in fragments], 'semantic': asdict(semantic)}))
        if not pairs:
            raise ValueError('No source pages')
        hierarchy = reconstruct_document(pairs)
        by_page = {p.number: (p, {b.ordinal: b for b in p.blocks}, s) for p,s in pairs}
        locations, texts, omitted = {}, {}, []
        for node in hierarchy.nodes:
            page, blocks, semantic = by_page[node.page]
            if node.source_kind == 'raw':
                block = blocks[node.source_index]
                box, ids, text = block.bbox, (block.ordinal,), block.text
            else:
                region = semantic.regions[node.source_index]
                box, ids, text = region.bbox, region.raw_ordinals, None
            x0,y0,x1,y1 = page.geometry.cropbox
            if (not all(map(isfinite, box)) or not (0 <= box[0] < box[2] <= x1-x0
                                                    and 0 <= box[1] < box[3] <= y1-y0)):
                omitted.append(node.id)
                continue
            locations[node.id] = SourceLocation(node.page, box, ids)
            texts[node.id] = text
        counts = Counter()
        objects = []
        for node in hierarchy.nodes:
            if node.id not in locations:
                continue
            parent = node.parent if node.parent in locations else None
            objects.append(DocumentObject(node.id, node.kind, parent, counts[parent], None,
                                          texts[node.id], (locations[node.id],)))
            counts[parent] += 1
        document = StructuredDocument(run, raw_run, DOCUMENT_CONTRACT_VERSION, tuple(objects))
        manifest = canonical({'schema_version': '1.0', 'structure_run_id': run, 'raw_run_id': raw_run,
                              'configuration': self.configuration(), 'order_status': hierarchy.order_status,
                              'projection_sha256': digest(canonical(asdict(document))),
                              'page_sha256': [digest(s) for s in records],
                              'nodes': [asdict(n) for n in hierarchy.nodes],
                              'continuations': [asdict(c) for c in hierarchy.continuations],
                              'projection_omissions': omitted})
        issues = [ValidationIssue('SEMANTIC_PROVISIONAL', 'WARNING', 'Semantic labels and hierarchy are not adjudicated.')]
        issues.extend(ValidationIssue('PROJECTION_OMITTED', 'WARNING', 'Invalid source bounds; retained in evidence.', i) for i in omitted)
        return document, tuple(issues), Evidence(manifest, tuple(records))
