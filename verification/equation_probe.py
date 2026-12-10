"""Regression/Development-only equation source extraction, no source text in report."""
import argparse
from collections import Counter
from dataclasses import asdict
from pathlib import Path
import hashlib
import json
from time import perf_counter

from document.evidence import canonical, digest
from document.equations import extract_equations
from document.integrated_parser import IntegratedParser
from reader.pdf_reader import PDFReader, horizontal_fragments


def iou(a,b):
    intersect = max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    union = (a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-intersect
    return intersect/union if union>0 else 0


def run(root, manifest, references):
    output=[]
    refs={(x['id'],x['page']):x for x in references['pages']}
    reader=PDFReader();parser=IntegratedParser()
    for ident,name,_,role,count,size,sha in manifest['papers']:
        if role not in ('regression','development'):
            continue
        path=root/name
        if path.stat().st_size!=size or hashlib.sha256(path.read_bytes()).hexdigest()!=sha:
            raise ValueError('PDF identity mismatch')
        inputs=tuple((p,d,horizontal_fragments(d)) for p,d in reader.pages_with_detail(path))
        raw=tuple(p for p,_,_ in inputs)
        if len(raw)!=count:raise ValueError('Page count mismatch')
        doc,_,evidence=parser.parse('structure-'+ident,'raw-'+ident,raw,inputs)
        before=digest(canonical([asdict(doc),asdict(evidence)]))
        start=perf_counter();equations=extract_equations(doc,raw,parser.configuration(),evidence);elapsed=perf_counter()-start
        if before!=digest(canonical([asdict(doc),asdict(evidence)])):
            raise ValueError('Source mutation')
        # Independent checks against original rawdict and RawBlock, no matching algorithm imported.
        for e in equations:
            p,d,_=inputs[e.page-1]
            by_id={b.ordinal:b for b in p.blocks}
            for part in e.parts:
                if part.raw_text!=by_id[part.raw_ordinal].text or part.bbox!=by_id[part.raw_ordinal].bbox:
                    raise ValueError('Raw source mismatch')
                for g in part.glyphs:
                    bi,li,si,ci=g.ref
                    c=d['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]
                    if (g.text,g.bbox,g.origin)!=(c['c'],tuple(c['bbox']),tuple(c['origin'])):
                        raise ValueError('Glyph source mismatch')
        annotations=[]
        for (rid,pg),ref in refs.items():
            if rid!=ident:continue
            if ref['sha256']!=sha:raise ValueError('Reference hash mismatch')
            candidates=[e for e in equations if e.page==pg]
            for target in ref['equations']:
                scores=[iou(target['bbox'],e.bbox) for e in candidates if e.label==target['label']]
                any_scores=[iou(target['bbox'],e.bbox) for e in candidates]
                baseline=[iou(target['bbox'],o.locations[0].bbox) for o in doc.objects if o.kind=='equation' and o.locations[0].page==pg]
                annotations.append({'page':pg,'label':target['label'],'baseline_location_iou':round(max(baseline,default=0.),6),
                                    'best_location_iou':round(max(any_scores,default=0.),6),'label_location_iou':round(max(scores,default=0.),6)})
        output.append({'id':ident,'pages':count,'raw_blocks':sum(len(p.blocks) for p in raw),
                       'equation_hypotheses':len(equations),'labeled':sum(e.label is not None for e in equations),
                       'status':dict(Counter(e.status for e in equations)),
                       'part_mapping':dict(Counter(p.mapping for e in equations for p in e.parts)),
                       'glyph_refs':sum(len(p.glyphs) for e in equations for p in e.parts),
                       'source_checks':'PASS','raw_evidence_unchanged':True,'equation_sha256':digest(canonical([asdict(e) for e in equations])),
                       'source_sha256':before,'annotations':annotations,'elapsed_ms':round(elapsed*1000,3)})
    return output


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('pdf_root',type=Path);p.add_argument('--manifest',type=Path,required=True);p.add_argument('--reference',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    result=run(a.pdf_root,json.loads(a.manifest.read_text()),json.loads(a.reference.read_text()))
    with a.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
