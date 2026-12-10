"""Measure table-grid proxy recall against frozen visual boxes, not semantic fidelity."""
import argparse
import hashlib
import json
from pathlib import Path

from document.objects import detect_page_objects
from reader.pdf_reader import PDFReader


def intersection(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def iou(a, b):
    overlap = intersection(a, b)
    union = intersection(a, a) + intersection(b, b) - overlap
    return overlap / union if union else 0.0


def evaluate(page, tables):
    result = detect_page_objects(page)
    regions = result.segmentation.regions
    unresolved = set(result.segmentation.layout.unresolved)
    grids = [c for c in result.candidates if c.kind == 'aligned_text_grid']
    rows = []
    for table in tables:
        box = table['bbox']
        text = [b for b in page.blocks if b.kind == 'text' and intersection(b.bbox, box) > 0]
        ids = {b.ordinal for b in text}
        rows.append({
            'id': table['id'],
            'best_grid_iou': max((iou(c.bbox, box) for c in grids), default=0.0),
            'touching_text_blocks': len(text),
            'multiline_text_blocks': sum(len((b.text or '').splitlines()) > 1 for b in text),
            'regions_with_touching_text': sum(bool(ids.intersection(r.block_ordinals)) for r in regions),
            'unresolved_touching_text': len(ids & unresolved),
        })
    return {'page': page.number, 'grid_count': len(grids), 'tables': rows}


def run(path, labels, reader):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != labels['sha256']:
            raise ValueError('Reference PDF hash mismatch')
    expected = {p['page']: p['tables'] for p in labels['pages']}
    if not expected or len(expected) != len(labels['pages']) or any(len(tables) != 1 for tables in expected.values()):
        raise ValueError('Pilot requires one table per distinct reference page')
    rows = [evaluate(p, expected[p.number]) for p in reader.pages(path) if p.number in expected]
    if {p['page'] for p in rows} != set(expected):
        raise ValueError('Reference page missing')
    tables = [t for p in rows for t in p['tables']]
    return {'reader': reader.info.engine, 'pages': rows, 'tables': len(tables),
            'grid_proxy_hits_iou_0_5': sum(t['best_grid_iou'] >= .5 for t in tables)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('--labels', type=Path, required=True)
    parser.add_argument('--trusted-candidate', action='store_true')
    args = parser.parse_args()
    labels = json.loads(args.labels.read_text(encoding='utf-8'))
    reports = [run(args.pdf, labels, PDFReader())]
    if args.trusted_candidate:
        from verification.reader_candidate import CandidateReader
        reports.append(run(args.pdf, labels, CandidateReader(trusted_fixtures=True)))
    print(json.dumps(reports, indent=2))


if __name__ == '__main__':
    main()
