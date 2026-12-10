"""Compare the prior detector with generalized alignment; holdout not used."""
import argparse
import hashlib
import importlib.util
import json
import sys
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from statistics import median

from document.objects import detect_page_objects
from document.text_geometry import detect_text_grids
from reader.pdf_reader import PDFReader, horizontal_fragments
from verification.reader_candidate import CandidateReader
from verification.fine_geometry_candidate import candidate_fragments
from verification.expanded_corpus import canonical, check_partition, validate_inputs
from verification.corpus_pilot import iou


def run(root, manifest, labels, prior):
    refs = validate_inputs(manifest, labels)
    spec = importlib.util.spec_from_file_location('prior_geometry', prior)
    old = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = old
    spec.loader.exec_module(old)
    reports = []
    for reader, adapt in ((PDFReader(), horizontal_fragments),
                          (CandidateReader(trusted_fixtures=True), candidate_fragments)):
        for ident, name, _, role, count, size, digest in manifest['papers']:
            if role == 'holdout':
                continue
            path = root / name
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest or path.stat().st_size != size:
                raise ValueError('PDF identity mismatch')
            row = dict(reader=reader.info.engine, id=ident, pages=0, blocks=0, fragments=0,
                       prior_grids=0, grids=0, prior_lost=0, multi_column=0, annotations=[])
            h = hashlib.sha256()
            times_old, times_new = [], []
            for page in reader.pages(path):
                physical = detect_page_objects(page)
                check_partition(page, physical)
                h.update(canonical([asdict(page), asdict(physical)]) + b'\n')
                fs = adapt(reader.detailed_layout(path, page.number))
                w = page.geometry.cropbox[2]-page.geometry.cropbox[0]
                start = perf_counter(); before = old.detect_text_grids(fs, w); times_old.append(perf_counter()-start)
                if [(g.bbox,g.rows) for g in before] != [(g.bbox,g.rows) for g in detect_text_grids(fs, w)]:
                    raise ValueError('Default detector regression')
                start = perf_counter(); after = detect_text_grids(fs, w, generalized=True); times_new.append(perf_counter()-start)
                if after != detect_text_grids(fs[::-1], w, generalized=True):
                    raise ValueError('Order-dependent result')
                ids = {f.source for f in fs}
                if any(ref not in ids for g in after for r in g.rows for ref in r):
                    raise ValueError('Invalid detail reference')
                row['pages'] += 1
                row['blocks'] += len(page.blocks)
                row['fragments'] += len(fs)
                row['prior_grids'] += len(before)
                row['grids'] += len(after)
                row['prior_lost'] += len({g.rows for g in before}-{g.rows for g in after})
                row['multi_column'] += sum(len(g.rows[0]) > 2 for g in after)
                if (ident, page.number) in refs:
                    _, tables, front = refs[ident, page.number]
                    row['annotations'].append(dict(page=page.number,
                        prior_iou=[round(max((iou(g.bbox,b) for g in before),default=0.),6) for b in tables],
                        iou=[round(max((iou(g.bbox,b) for g in after),default=0.),6) for b in tables],
                        front_iou=[round(max((iou(g.bbox,b) for g in after),default=0.),6) for b in front]))
            if row['pages'] != count:
                raise ValueError('Page count mismatch')
            row.update(raw_layout_sha256=h.hexdigest(), prior_median_ms=round(1000*median(times_old),4),
                       median_ms=round(1000*median(times_new),4))
            reports.append(row)
            print(row['reader'], ident, row['prior_grids'], row['grids'], row['prior_lost'], flush=True)
    return reports


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('prior', type=Path)
    p.add_argument('output', type=Path)
    a = p.parse_args()
    data = Path(__file__).parent/'rev03_03c'
    result = run(a.root, json.loads((data/'corpus_manifest.json').read_text()),
                 json.loads((data/'development_labels.json').read_text()), a.prior)
    with a.output.open('x') as stream:
        json.dump(result,stream,indent=2);stream.write('\n')
