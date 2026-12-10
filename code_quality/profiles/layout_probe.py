"""Project-specific behavioral probes; executed only against a trusted copy."""
import json
import math
import statistics
import sys
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path.cwd()))
from research_app.core.contracts import Page, PageGeometry, RawBlock
from research_app.document.layout import analyze_page


def page(blocks):
    box = (0., 0., 600., 800.)
    return Page(1, '', PageGeometry(0, box, box, box), tuple(blocks))


def block(i, box, kind='text'):
    return RawBlock(i, kind, box, 'text' if kind == 'text' else None)


def columns():
    return [block(2*i+j, (50.+265*j, 100.+50*i, 285.+265*j, 120.+50*i))
            for i in range(4) for j in range(2)]


def record(id_, status, evidence):
    return {'id': id_, 'status': status, 'evidence': evidence}


def behavior():
    results = []
    left = [block(i, (50., y, 285., y+10)) for i, y in enumerate([20,40,60,650,670,690])]
    right = [block(i+6, (315., y, 550., y+10)) for i,y in enumerate([250,300,350,400])]
    r = analyze_page(page(left+right))
    results.append(record('CQ-02', 'FINDING' if r.gutter else 'CLEAR',
                          {'gutter': r.gutter, 'actual_vertical_overlap_pt': 0}))
    # Same physical geometry can encode a table OR two columns. No semantic oracle.
    r = analyze_page(page(columns()))
    results.append(record('CQ-03', 'REVIEW', {'gutter': r.gutter, 'order': r.reading_order,
                         'warnings': r.warnings, 'table_row_major': list(range(8)),
                         'reason': 'geometry alone cannot disambiguate table from prose'}))
    outside = [block(b.ordinal, (b.bbox[0], b.bbox[1]+900, b.bbox[2], b.bbox[3]+900)) for b in columns()]
    r = analyze_page(page(outside))
    results.append(record('CQ-04', 'FINDING' if r.gutter else 'CLEAR',
                          {'gutter': r.gutter, 'warnings': r.warnings, 'outside_blocks': 8}))
    p = page(columns()+[block(8,(40.,145.,560.,155.),'raster_image'),
                         block(9,(40.,245.,560.,255.),'raster_image'),
                         block(10,(60.,140.,100.,260.),'raster_image')])
    r = analyze_page(p)
    results.append(record('CQ-05', 'REVIEW', {'gutter': r.gutter,
        'region_of_crossing_block': [i for i,region in enumerate(r.regions) if 10 in region.block_ordinals],
        'regions': [{'kind': region.kind, 'ids': region.block_ordinals} for region in r.regions],
        'warnings': r.warnings, 'reason':'block 10 intersects two independent spanning bands; check specific uncertainty'}))
    r = analyze_page(page([block(0,(50.,100.,140.,120.)),block(1,(150.,98.,240.,118.))]))
    results.append(record('CQ-06','REVIEW' if r.reading_order != (0,1) else 'CLEAR',
                          {'order':r.reading_order,'left_to_right_hypothesis':[0,1], 'warnings':r.warnings}))
    return results


def performance():
    # Unique central endpoints; identical N distribution, no wall-time SLA.
    measurements = []
    for n in (500, 1000, 2000, 4000):
        blocks = []
        for i in range(n):
            x = 50.+(i%2)*265.+(i//2)/(n//2)*25
            y = 30.+(i//2)/(n//2)*700
            blocks.append(block(i,(x,y,x+235.,y+8.)))
        p = page(blocks)
        analyze_page(p)
        samples = []
        for _ in range(3):
            start = perf_counter(); analyze_page(p); samples.append((perf_counter()-start)*1000)
        measurements.append({'blocks': n, 'median_ms': statistics.median(samples), 'samples_ms': samples})
    exponent = math.log(measurements[-1]['median_ms']/measurements[0]['median_ms'], 8)
    return record('CQ-01','FINDING' if exponent >= 1.7 else 'REVIEW',
                  {'measurements':measurements,'empirical_exponent':exponent,
                   'screening_threshold':1.7,'reason':'empirical scaling, not a proof of asymptotic complexity'})


if __name__ == '__main__':
    print(json.dumps([*behavior(), performance()], indent=2))
