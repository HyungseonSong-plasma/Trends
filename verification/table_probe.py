"""Check native source references and known regular table shapes; no text in reports."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from time import perf_counter
from document.evidence import canonical,digest
from document.integrated_parser import IntegratedParser
from document.tables import extract_tables
from reader.pdf_reader import PDFReader,horizontal_fragments


def iou(a,b):
    overlap=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    union=(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-overlap
    return overlap/union if union>0 else 0.


def run(root, manifest, reference, baseline, selected=None):
    results=[]; hashes={r['id']:r['source_sha256'] for r in baseline}
    for ident,name,_,role,count,size,sha in manifest['papers']:
        if role not in ('regression','development') or (selected and ident not in selected):continue
        path=root/name
        if path.stat().st_size!=size or hashlib.sha256(path.read_bytes()).hexdigest()!=sha:raise ValueError('PDF identity mismatch')
        reader=PDFReader();parser=IntegratedParser()
        inputs=tuple((p,d,horizontal_fragments(d)) for p,d in reader.pages_with_detail(path));raw=tuple(p for p,_,_ in inputs)
        if len(raw)!=count:raise ValueError('Page count mismatch')
        doc,_,evidence=parser.parse('structure-'+ident,'raw-'+ident,raw,inputs)
        before=digest(canonical([asdict(doc),asdict(evidence)]))
        if before!=hashes[ident]:raise ValueError('Prior source hash mismatch')
        start=perf_counter();tables=extract_tables(doc,raw,parser.configuration(),evidence);elapsed=perf_counter()-start
        if before!=digest(canonical([asdict(doc),asdict(evidence)])):raise ValueError('Source mutation')
        for t in tables:
            p,d,fragments=inputs[t.page-1]
            ids={b.ordinal:b for b in p.blocks}; fs={f.source:f.bbox for f in fragments}
            record=json.loads(evidence.pages[t.page-1]); region=record['semantic']['regions'][t.region_index]
            if t.bbox!=tuple(region['bbox']) or t.caption_options!=tuple(region['caption_options']) or not set(t.raw_ordinals).issubset(ids):raise ValueError('Region source mismatch')
            if t.record_sha256!=digest(evidence.pages[t.page-1]) or t.detail_sha256!=record['detail_sha256'] or t.raw_sha256!=record['raw_sha256']:raise ValueError('Run snapshot mismatch')
            if t.representation=='RASTER' and (t.cells or not any(ids[i].kind=='raster_image' for i in t.raw_ordinals)):raise ValueError('Raster reference mismatch')
            for c in t.cells:
                if c.bbox!=fs[c.fragment]:raise ValueError('Fragment mismatch')
                native=[]
                for bi,li,si,ci in c.glyph_refs:
                    if (bi,li)!=c.fragment[:2]:raise ValueError('Native line mismatch')
                    native.append(d['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]['c'])
                if ''.join(native)!=c.native_text:raise ValueError('Glyph source mismatch')
        annotations=[];used=set()
        for ref in (r for r in reference['tables'] if r['id']==ident):
            options=[(iou(ref['bbox'],t.bbox),j,t) for j,t in enumerate(tables) if t.page==ref['page'] and j not in used]
            score,j,t=max(options,key=lambda a:a[0],default=(0.,None,None));hit=score>=.5
            if hit:used.add(j)
            annotations.append({'page':ref['page'],'reference_kind':ref['kind'],'reference_shape':ref['shape'],'iou':round(score,6),'hit':hit,
                                'shape':list(t.shape) if hit and t.shape else None,'cells':len(t.cells) if hit else 0,'status':t.status if hit else 'MISS',
                                'header_candidates':sum(c.role=='HEADER_CANDIDATE' for c in t.cells) if hit else 0,
                                'unit_candidates':sum(c.unit_text_candidate is not None for c in t.cells) if hit else 0})
        results.append({'id':ident,'pages':count,'raw_blocks':sum(len(p.blocks) for p in raw),'table_hypotheses':len(tables),
                        'representation':dict(Counter(t.representation for t in tables)),'status':dict(Counter(t.status for t in tables)),
                        'cells':sum(len(t.cells) for t in tables),'glyph_refs':sum(len(c.glyph_refs) for t in tables for c in t.cells),
                        'unassigned_glyph_refs':sum(len(t.unassigned_glyph_refs) for t in tables),
                        'header_candidates':sum(c.role=='HEADER_CANDIDATE' for t in tables for c in t.cells),
                        'unit_candidates':sum(c.unit_text_candidate is not None for t in tables for c in t.cells),
                        'source_sha256':before,'table_sha256':digest(canonical([asdict(t) for t in tables])),
                        'source_checks':'PASS','annotations':annotations,'elapsed_ms':round(elapsed*1000,3)})
        print(ident,results[-1]['table_hypotheses'],results[-1]['cells'],results[-1]['status'],flush=True)
    return results


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--manifest',type=Path,required=True);p.add_argument('--reference',type=Path,required=True);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--select',nargs='*');a=p.parse_args()
    result=run(a.pdf_root,json.loads(a.manifest.read_text()),json.loads(a.reference.read_text()),json.loads(a.baseline.read_text()),a.select)
    with a.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
