"""Check semantic hypotheses against frozen visual boxes; no holdout inference."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from document.semantic import classify_page
from document.contracts import ObjectType
from document.structure_parser import StructureParser
from reader.pdf_reader import PDFReader, horizontal_fragments
from verification.reader_candidate import CandidateReader
from verification.fine_geometry_candidate import candidate_fragments


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def iou(a, b):
    def area(box):
        return max(0, box[2]-box[0])*max(0, box[3]-box[1])
    overlap = area((max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])))
    union = area(a)+area(b)-overlap
    return overlap/union if union else 0.


def check(page, fragments, result):
    raw = Counter(b.ordinal for b in page.blocks)
    if raw != Counter(b.ordinal for b in result.blocks):
        raise ValueError('Raw label conservation failure')
    labels = {b.ordinal:b.kind for b in result.blocks}
    if any(labels[i] != ObjectType.UNKNOWN for i in result.physical.segmentation.layout.unresolved):
        raise ValueError('Unresolved block assigned semantic label')
    refs = {f.source for f in fragments}
    accepted = []
    for region in result.regions:
        if not set(region.raw_ordinals).issubset(raw):
            raise ValueError('Broken raw reference')
        if any(labels.get(i) != ObjectType.CAPTION for i in region.caption_options):
            raise ValueError('Broken caption reference')
        if region.grid and any(i not in refs for row in region.grid.rows for i in row):
            raise ValueError('Broken detail reference')
        if region.kind != ObjectType.UNKNOWN:
            if len(region.caption_options) != 1:
                raise ValueError('Ambiguous promotion')
            accepted.extend(region.caption_options)
    if len(accepted) != len(set(accepted)):
        raise ValueError('Caption assigned twice')


def run(root, base, references):
    manifest = json.loads((base/'corpus_manifest.json').read_text())
    development = json.loads((base/'development_labels.json').read_text())
    expected = {(r['reader'],r['id']):r['raw_layout_sha256'] for r in json.loads((base/'general_repeat.json').read_text())}
    targets = {(i,p):[('table',box) for box in tables]+[('not_table',box) for box in front]
               for i,p,_,tables,front in development['pages']}
    for i,p,boxes in references['figure_boxes']:
        targets.setdefault((i,p),[]).extend(('figure',box) for box in boxes)
    block_targets = {}
    for ident, page, kind, box in references['block_boxes']:
        block_targets.setdefault((ident,page),[]).append((kind,box))
    reports = []
    for reader,adapt in ((PDFReader(),horizontal_fragments),(CandidateReader(trusted_fixtures=True),candidate_fragments)):
        for ident,name,_,role,pages,size,digest in manifest['papers']:
            if role == 'holdout':
                continue
            path = root/name
            if path.stat().st_size != size or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError('PDF identity mismatch')
            old_hash, new_hash = hashlib.sha256(), hashlib.sha256()
            block_counts, region_counts, reasons = Counter(), Counter(), Counter()
            annotations, block_annotations, times = [], [], []
            raw_pages = tuple(reader.pages(path))
            old_document, _ = StructureParser().parse('verification','verification',raw_pages)
            old_labels = {(loc.page,i):obj.kind.value for obj in old_document.objects for loc in obj.locations for i in loc.block_ordinals}
            old_counts = Counter(old_labels.values())
            count = raw_count = 0
            for page in raw_pages:
                detail = reader.detailed_layout(path,page.number)
                fragments = adapt(detail)
                snapshot = hashlib.sha256(canonical(detail)).hexdigest()
                start = perf_counter()
                result = classify_page(page,fragments,detail_sha256=snapshot)
                times.append(perf_counter()-start)
                check(page,fragments,result)
                if result != classify_page(page,fragments[::-1],detail_sha256=snapshot):
                    raise ValueError('Fragment permutation changed output')
                old_hash.update(canonical([asdict(page),asdict(result.physical)])+b'\n')
                new_hash.update(canonical(asdict(result))+b'\n')
                count += 1
                raw_count += len(page.blocks)
                block_counts.update(b.kind.value for b in result.blocks)
                region_counts.update(r.kind.value for r in result.regions)
                reasons.update(r.reason for r in result.regions)
                for kind,box in targets.get((ident,page.number),[]):
                    target = 'table' if kind == 'not_table' else kind
                    annotations.append(dict(page=page.number,kind=kind,bbox=box,
                        any_iou=round(max((iou(box,r.bbox) for r in result.regions),default=0.),6),
                        classified_iou=round(max((iou(box,r.bbox) for r in result.regions if r.kind.value==target),default=0.),6)))
                labels = {label.ordinal:label.kind.value for label in result.blocks}
                for kind,box in block_targets.get((ident,page.number),[]):
                    block_annotations.append(dict(page=page.number,kind=kind,bbox=box,
                        any_iou=round(max((iou(box,b.bbox) for b in page.blocks),default=0.),6),
                        old_iou=round(max((iou(box,b.bbox) for b in page.blocks if old_labels.get((page.number,b.ordinal))==kind),default=0.),6),
                        new_iou=round(max((iou(box,b.bbox) for b in page.blocks if labels[b.ordinal]==kind),default=0.),6)))
            if count != pages or old_hash.hexdigest() != expected[reader.info.engine,ident]:
                raise ValueError('Physical baseline mismatch')
            row=dict(reader=reader.info.engine,id=ident,pages=count,raw_blocks=raw_count,
                old_block_labels=dict(old_counts),block_annotations=block_annotations,block_labels=dict(block_counts),regions=dict(region_counts),region_reasons=dict(reasons),annotations=annotations,
                raw_layout_sha256=old_hash.hexdigest(),semantic_sha256=new_hash.hexdigest(),median_ms=round(1000*median(times),4))
            reports.append(row)
            print(reader.info.engine,ident,count,dict(region_counts),flush=True)
    return reports


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    a = p.parse_args()
    base = Path(__file__).parent
    rows = run(a.root,base/'rev03_03c',json.loads((base/'rev03_04a/reference.json').read_text()))
    with a.output.open('x') as stream:
        json.dump(rows,stream,indent=2);stream.write('\n')
