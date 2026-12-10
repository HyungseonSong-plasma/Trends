"""Development/regression corpus baseline; no holdout inference."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from document import layout
from document.objects import detect_page_objects
from reader.pdf_reader import PDFReader
from verification.corpus_pilot import evaluate, iou

THRESHOLDS = (0.04, 0.08, 0.12, 0.16)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def check_partition(page, result):
    seg = result.segmentation
    raw = Counter(b.ordinal for b in page.blocks)
    pending = Counter(seg.layout.unresolved)
    placed = Counter(seg.layout.reading_order)
    region_ids = Counter(i for r in seg.regions for i in r.block_ordinals)
    candidate_ids = Counter(i for c in result.candidates for i in c.block_ordinals)
    if raw != pending + placed or region_ids != placed or candidate_ids != placed:
        raise ValueError('Block conservation failure')
    for region in seg.regions:
        if not set(region.block_ordinals).issubset(seg.layout.regions[region.layout_region_index].block_ordinals):
            raise ValueError('Region parent mismatch')
    for candidate in result.candidates:
        if not set(candidate.block_ordinals).issubset(seg.regions[candidate.region_ordinal].block_ordinals):
            raise ValueError('Candidate parent mismatch')


def validate_inputs(manifest, labels):
    if manifest['roles_frozen'] is not True:
        raise ValueError('Corpus roles must be frozen')
    papers = {row[0]: row for row in manifest['papers']}
    if len(papers) != len(manifest['papers']) or len({row[-1] for row in papers.values()}) != len(papers):
        raise ValueError('Duplicate paper ID or hash')
    if any(row[3] not in ('regression', 'development', 'holdout') for row in papers.values()):
        raise ValueError('Unknown dataset role')
    by_id = {}
    for ident, page, columns, tables, front in labels['pages']:
        if ident not in papers or papers[ident][3] != 'development' or not 1 <= page <= papers[ident][4]:
            raise ValueError('Label outside development split')
        if (ident, page) in by_id or columns not in (1, 2, None):
            raise ValueError('Invalid or duplicate page label')
        by_id[ident, page] = columns, tables, front
    return by_id


def baseline(root, manifest, labels, readers):
    by_id = validate_inputs(manifest, labels)
    output = {'readers': [], 'holdout_inference_pages': 0}
    for reader in readers:
        report = {'reader': asdict(reader.info), 'papers': [], 'annotations': []}
        for ident, filename, source, role, pages, size, digest in manifest['papers']:
            if role == 'holdout':
                continue
            row = {'id': ident, 'role': role, 'status': 'PASS', 'pages': 0, 'blocks': 0,
                   'unresolved': 0, 'gutters': 0, 'kinds': {}, 'textless_pages': 0}
            h = hashlib.sha256()
            counts = Counter()
            try:
                path = root / filename
                with path.open('rb') as stream:
                    if hashlib.file_digest(stream, 'sha256').hexdigest() != digest or path.stat().st_size != size:
                        raise ValueError('PDF identity mismatch')
                for page in reader.pages(path):
                    result = detect_page_objects(page)
                    check_partition(page, result)
                    row['pages'] += 1
                    if page.number != row['pages']:
                        raise ValueError('Noncontiguous pages')
                    row['blocks'] += len(page.blocks)
                    row['unresolved'] += len(result.segmentation.layout.unresolved)
                    row['gutters'] += result.segmentation.layout.gutter is not None
                    row['textless_pages'] += not bool(page.text.strip())
                    counts.update(c.kind for c in result.candidates)
                    h.update(canonical([asdict(page), asdict(result)]) + b'\n')
                    if (ident, page.number) in by_id:
                        columns, tables, front = by_id[ident, page.number]
                        flags = []
                        for threshold in THRESHOLDS:
                            with patch.object(layout, 'MIN_VERTICAL_SUPPORT', threshold):
                                flags.append(layout.analyze_page(page).gutter is not None)
                        boxes = [{'id': f'T{i+1}', 'bbox': box} for i, box in enumerate(tables)]
                        boxes += [{'id': f'F{i+1}', 'bbox': box} for i, box in enumerate(front)]
                        annotation = evaluate(page, boxes)
                        images = [b.bbox for b in page.blocks if b.kind == 'raster_image']
                        for target, scored in zip(boxes, annotation['tables'], strict=True):
                            scored['best_raster_iou'] = max((iou(b, target['bbox']) for b in images), default=0.0)
                        report['annotations'].append({'id': ident, 'page': page.number, 'body_columns': columns,
                                                      'gutter_by_threshold': flags, **annotation})
                if row['pages'] != pages:
                    raise ValueError('Page count mismatch')
                row['sha256_result'] = h.hexdigest()
            except Exception as exc:
                row['status'] = 'ERROR'
                row['error'] = f'{type(exc).__name__}: {exc}'
            row['kinds'] = dict(sorted(counts.items()))
            report['papers'].append(row)
        output['readers'].append(report)
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pdf_root', type=Path)
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--labels', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--trusted-candidate', action='store_true')
    a = p.parse_args()
    manifest = json.loads(a.manifest.read_text())
    labels = json.loads(a.labels.read_text())
    readers = [PDFReader()]
    if a.trusted_candidate:
        from verification.reader_candidate import CandidateReader
        readers.append(CandidateReader(trusted_fixtures=True))
    result = baseline(a.pdf_root, manifest, labels, readers)
    with a.output.open('xb') as stream:
        stream.write(canonical(result) + b'\n')
    return int(any(p['status'] != 'PASS' for r in result['readers'] for p in r['papers']))


if __name__ == '__main__':
    raise SystemExit(main())
