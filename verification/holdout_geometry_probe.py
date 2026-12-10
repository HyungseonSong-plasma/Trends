"""One-time frozen holdout inference; no calibration or semantic accuracy claims."""
import hashlib
import json
from pathlib import Path
from dataclasses import asdict

from document.objects import detect_page_objects
from document.text_geometry import detect_text_grids, central_gutter
from reader.pdf_reader import PDFReader, horizontal_fragments
from verification.reader_candidate import CandidateReader
from verification.fine_geometry_candidate import candidate_fragments
from verification.expanded_corpus import canonical, check_partition
from verification.corpus_pilot import iou


def blob(path):
    data = path.read_bytes()
    return hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()


def run(root, manifest, labels):
    project = Path(__file__).resolve().parents[1]
    if blob(project/'document/text_geometry.py') != labels['frozen_detector_git_blob'] or blob(project/'verification/fine_geometry_candidate.py') != labels['frozen_adapter_git_blob']:
        raise ValueError('Holdout freeze mismatch')
    if not manifest['roles_frozen']:
        raise ValueError('Split not frozen')
    refs = {(ident, page):(columns, boxes) for ident,page,columns,boxes in labels['pages']}
    report = []
    for reader, adapt in ((PDFReader(), horizontal_fragments), (CandidateReader(trusted_fixtures=True), candidate_fragments)):
        for ident, name, _, role, count, size, digest in manifest['papers']:
            if role != 'holdout':
                continue
            path = root/name
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest or path.stat().st_size != size:
                raise ValueError('PDF identity mismatch')
            row = dict(reader=reader.info.engine,id=ident,pages=0,blocks=0,fragments=0,prior_grids=0,grids=0,annotations=[])
            h = hashlib.sha256()
            for page in reader.pages(path):
                physical = detect_page_objects(page)
                check_partition(page, physical)
                fs = adapt(reader.detailed_layout(path,page.number))
                x0,y0,x1,y1 = page.geometry.cropbox
                old = detect_text_grids(fs,x1-x0)
                new = detect_text_grids(fs,x1-x0,generalized=True)
                ids = {f.source for f in fs}
                if new != detect_text_grids(fs[::-1],x1-x0,generalized=True) or any(ref not in ids for g in new for r in g.rows for ref in r):
                    raise ValueError('Invalid geometry evidence')
                h.update(canonical([asdict(page),asdict(physical)])+b'\n')
                row['pages'] += 1
                row['blocks'] += len(page.blocks)
                row['fragments'] += len(fs)
                row['prior_grids'] += len(old)
                row['grids'] += len(new)
                if (ident,page.number) in refs:
                    columns, boxes = refs[ident,page.number]
                    row['annotations'].append(dict(page=page.number,columns=columns,
                        old_gutter=physical.segmentation.layout.gutter is not None,
                        supplemental_gutter=central_gutter(fs,x1-x0,y1-y0) is not None,
                        prior_grids=len(old),grids=len(new),
                        prior_iou=[round(max((iou(g.bbox,b) for g in old),default=0.),6) for b in boxes],
                        iou=[round(max((iou(g.bbox,b) for g in new),default=0.),6) for b in boxes]))
            if row['pages'] != count or {a['page'] for a in row['annotations']} != {n for i,n in refs if i==ident}:
                raise ValueError('Missing page')
            row['raw_layout_sha256'] = h.hexdigest()
            report.append(row)
    return report


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    a = p.parse_args()
    data = Path(__file__).parent/'rev03_03c'
    report = run(a.root,json.loads((data/'corpus_manifest.json').read_text()),json.loads((data/'holdout_labels.json').read_text()))
    with a.output.open('x') as stream:
        json.dump(report,stream,indent=2);stream.write('\n')
