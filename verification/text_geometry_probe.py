"""Evaluate supplemental legacy geometry on frozen regression/development splits."""
import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from statistics import median

from document.objects import detect_page_objects
from document.text_geometry import central_gutter, detect_text_grids
from reader.pdf_reader import PDFReader, horizontal_fragments
from verification.corpus_pilot import iou
from verification.expanded_corpus import canonical, check_partition, validate_inputs


def run(root, manifest, labels):
    refs = validate_inputs(manifest, labels)
    reader = PDFReader()
    reports = []
    for ident, name, _, role, count, size, digest in manifest['papers']:
        if role == 'holdout':
            continue
        path = root / name
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest or path.stat().st_size != size:
                raise ValueError('PDF identity mismatch')
        h = hashlib.sha256()
        row = {'id': ident, 'pages': 0, 'blocks': 0, 'fragments': 0, 'grids': 0,
               'central_gutters': 0, 'annotations': []}
        baseline_times, extra_times = [], []
        for page in reader.pages(path):
            start = perf_counter()
            before = detect_page_objects(page)
            baseline_times.append(perf_counter()-start)
            check_partition(page, before)
            h.update(canonical([asdict(page), asdict(before)]) + b'\n')
            start = perf_counter()
            detail = reader.detailed_layout(path, page.number)
            fs = horizontal_fragments(detail)
            grids = detect_text_grids(fs, detail['width'])
            gutter = central_gutter(fs, detail['width'], detail['height'])
            extra_times.append(perf_counter()-start)
            ids = {f.source for f in fs}
            if any(ref not in ids for grid in grids for pair in grid.rows for ref in pair):
                raise ValueError('Broken detail reference')
            if grids != detect_text_grids(fs[::-1], detail['width']):
                raise ValueError('Order-dependent output')
            row['pages'] += 1
            row['blocks'] += len(page.blocks)
            row['fragments'] += len(fs)
            row['grids'] += len(grids)
            row['central_gutters'] += gutter is not None
            if (ident, page.number) in refs:
                columns, tables, front = refs[ident, page.number]
                row['annotations'].append({'page': page.number, 'body_columns': columns,
                    'old_gutter': before.segmentation.layout.gutter is not None, 'new_gutter': gutter is not None,
                    'grid_count': len(grids), 'table_iou': [round(max((iou(b, g.bbox) for g in grids), default=0.), 6) for b in tables],
                    'front_iou': [round(max((iou(b, g.bbox) for g in grids), default=0.), 6) for b in front]})
        if row['pages'] != count:
            raise ValueError('Page count mismatch')
        row['raw_layout_sha256'] = h.hexdigest()
        row['baseline_median_ms'] = round(1000*median(baseline_times), 4)
        row['extra_median_ms'] = round(1000*median(extra_times), 4)
        reports.append(row)
    return reports


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pdf_root', type=Path)
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--labels', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    result = run(a.pdf_root, json.loads(a.manifest.read_text()), json.loads(a.labels.read_text()))
    with a.output.open('x') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    main()
