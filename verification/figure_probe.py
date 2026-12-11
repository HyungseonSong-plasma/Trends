"""Independent source reference checks and selected visual location proxy; no article text in reports."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from time import perf_counter
from document.evidence import canonical,digest
from document.integrated_parser import IntegratedParser
from document.figures import extract_figures
from reader.pdf_reader import PDFReader,horizontal_fragments


def iou(a,b):
    area=lambda b:(b[2]-b[0])*(b[3]-b[1])
    x=max(0,min(a[2],b[2])-max(a[0],b[0]));y=max(0,min(a[3],b[3])-max(a[1],b[1]))
    overlap=x*y;union=area(a)+area(b)-overlap
    return overlap/union if union>0 else 0.


def native(detail,refs):
    result=[]
    for bi,li,si,ci in refs:
        g=detail['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]
        result.append(g['c'])
    if len(refs)!=len(set(refs)):raise ValueError('Duplicate glyph reference')
    return ''.join(result)


def run(root,manifest,reference,baseline,selected=None):
    hashes={r['id']:r['source_sha256'] for r in baseline};results=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        if role not in ('regression','development') or (selected and ident not in selected):continue
        path=root/name
        if path.stat().st_size!=size or hashlib.sha256(path.read_bytes()).hexdigest()!=sha:raise ValueError('PDF identity mismatch')
        reader=PDFReader();parser=IntegratedParser()
        inputs=tuple((p,d,horizontal_fragments(d)) for p,d in reader.pages_with_detail(path));raw=tuple(p for p,_,_ in inputs)
        if len(raw)!=count:raise ValueError('Page count mismatch')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inputs)
        before=digest(canonical([asdict(doc),asdict(e)]))
        if before!=hashes[ident]:raise ValueError('Prior source hash mismatch')
        start=perf_counter();figures=extract_figures(doc,raw,parser.configuration(),e);elapsed=perf_counter()-start
        if before!=digest(canonical([asdict(doc),asdict(e)])):raise ValueError('Source mutation')
        expected=set()
        for p,serialized in zip(raw,e.pages,strict=True):
            rec=json.loads(serialized)
            expected.update((p.number,i) for i,r in enumerate(rec['semantic']['regions']) if r['kind']=='figure')
        if {(f.page,f.region_index) for f in figures}!=expected or len(figures)!=len(expected):raise ValueError('Figure partition mismatch')
        relations=json.loads(e.manifest)['continuations']
        for f in figures:
            p,d,_=inputs[f.page-1];blocks={b.ordinal:b for b in p.blocks};rec=json.loads(e.pages[f.page-1]);r=rec['semantic']['regions'][f.region_index]
            if (f.bbox!=tuple(r['bbox']) or f.image_ordinals!=tuple(r['raw_ordinals']) or tuple(c.raw_ordinal for c in f.captions)!=tuple(r['caption_options'])
                    or f.record_sha256!=digest(e.pages[f.page-1]) or f.detail_sha256!=rec['detail_sha256'] or f.raw_sha256!=rec['raw_sha256']
                    or f.raw_run_id!=doc.raw_run_id or f.structure_run_id!=doc.structure_run_id):raise ValueError('Figure source mismatch')
            for i in f.image_ordinals:
                if blocks[i].kind!='raster_image':raise ValueError('Nonraster image reference')
            for c in f.captions:
                b=blocks[c.raw_ordinal];text=native(d,c.glyph_refs)
                expected_continuations=tuple(rel['blocks'][1] for rel in relations if rel['kind']=='caption' and rel['page']==f.page and rel['blocks'][0]==c.raw_ordinal)
                if c.raw_text!=b.text or c.bbox!=b.bbox or c.continuation_options!=expected_continuations:raise ValueError('Caption source mismatch')
                eq=''.join(text.split())==''.join(c.raw_text.split())
                if (c.mapping=='MATCH_NONWHITESPACE')!=(bool(c.glyph_refs) and eq):raise ValueError('Caption mapping mismatch')
            for t in f.figure_text:
                if native(d,t.glyph_refs)!=t.native_text or any(ref[:2]!=t.line for ref in t.glyph_refs):raise ValueError('Figure native text mismatch')
            if (f.axes,f.legend,f.panel_geometry)!=('NOT_EVALUATED',)*3:raise ValueError('Unsupported semantic claim')
        matches=[];used=set()
        for rid,page,boxes in reference['figure_boxes']:
            if rid!=ident:continue
            for b in boxes:
                score,j=max(((iou(b,f.bbox),j) for j,f in enumerate(figures) if f.page==page and j not in used),default=(0.,None))
                hit=score>=reference['iou_threshold']
                if hit:used.add(j)
                matches.append({'page':page,'iou':round(score,6),'hit':hit,'status':figures[j].status if hit else 'MISS'})
        row={'id':ident,'pages':count,'raw_blocks':sum(len(p.blocks) for p in raw),'figure_hypotheses':len(figures),
             'status':dict(Counter(f.status for f in figures)),'image_occurrences':sum(len(f.image_ordinals) for f in figures),
             'caption_options':sum(len(f.captions) for f in figures),'caption_mapping':dict(Counter(c.mapping for f in figures for c in f.captions)),
             'caption_glyph_refs':sum(len(c.glyph_refs) for f in figures for c in f.captions),'caption_panel_mentions':sum(len(c.panel_mentions) for f in figures for c in f.captions),
             'caption_continuations':sum(len(c.continuation_options) for f in figures for c in f.captions),
             'native_text_lines':sum(len(f.figure_text) for f in figures),'native_text_glyph_refs':sum(len(t.glyph_refs) for f in figures for t in f.figure_text),
             'native_panel_markers':sum(t.panel_marker_candidate is not None for f in figures for t in f.figure_text),
             'source_sha256':before,'figure_sha256':digest(canonical([asdict(f) for f in figures])),
             'source_checks':'PASS','annotations':matches,'elapsed_ms':round(elapsed*1000,3)}
        results.append(row);print(ident,row['figure_hypotheses'],row['status'],flush=True)
    return results


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--manifest',type=Path,required=True);p.add_argument('--reference',type=Path,required=True);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--select',nargs='*');a=p.parse_args()
    result=run(a.pdf_root,json.loads(a.manifest.read_text()),json.loads(a.reference.read_text()),json.loads(a.baseline.read_text()),a.select)
    with a.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
