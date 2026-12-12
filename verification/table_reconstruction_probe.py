"""Text-free comparison of real table fragments; full native text stays in memory."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,iou
from verification.reference_review import inputs,normalize
from verification.equation_regression_trace import fraction

PLAN=ROOT/'rev04e05i'/'evaluation_plan.json'
BASE=ROOT/'rev04e05h'/'result.json'
G=ROOT/'rev04e05g'/'result.json'

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.table_reconstruction import reconstruct_table_alternatives
    from document.tables import extract_tables
    manifest,pages=inputs();old=load(BASE)['diagnostic'];g=load(G)['diagnostic']
    sources={p['id']:p['source_sha256'] for p in g['papers']}
    results=[];papers=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'Source mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count mismatch')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();need(before==sources[ident],'Source drift')
        args=doc,raw,conf,e;out=reconstruct_table_alternatives(*args)
        need(out==reconstruct_table_alternatives(*args) and source()==before,'Mutation or nondeterminism')
        tables=extract_tables(*args);snap=e.verify(doc,raw,conf,_snapshot=True)
        for t in out:
            i=next(i for i,p in enumerate(raw) if p.number==t.page);record=snap.pages[i];p=raw[i]
            need(t.record_sha256==snap.manifest['page_sha256'][i] and t.raw_sha256==record['raw_sha256'] and t.detail_sha256==record['detail_sha256'],'Source binding drift')
            prior=next(x for x in old['changes'] if x['paper']==ident and x['page']==t.page)
            anchor=next(x for x in tables if x.page==t.page and x.region_index==t.anchor_index)
            x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            refpage=next(x for x in pages if x['id']==ident and x['page']==t.page)
            ref=next(x for x in refpage['objects'] if x['kind']=='table')
            pieces=[piece for row in t.rows for cell in row.cells for piece in cell.pieces]
            frag={tuple(f['source']):tuple(f['bbox']) for f in record['fragments']}
            need(len({x.fragment for x in pieces})==len(pieces),'Duplicate fragment')
            for piece in pieces:
                need(piece.bbox==frag[piece.fragment],'Fragment bbox drift')
                chars=[record['detail']['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]['c'] for bi,li,si,ci in piece.glyph_refs]
                need(''.join(chars)==piece.native_text,'Native text drift')
            def stats(ps):return {'fragments':len(ps),'distinct_glyphs':len({r for p in ps for r in p.glyph_refs}),'glyph_occurrences':sum(len(p.glyph_refs) for p in ps)}
            core=[x for row in t.rows if row.role=='CORE' for cell in row.cells for x in cell.pieces]
            need({x.fragment for x in core}=={tuple(f) for row in record['semantic']['regions'][t.alternative_index]['grid']['rows'] for f in row},'Core drift')
            bbox=normalize(t.body_bbox,w,h)
            results.append({'paper':ident,'page':t.page,'status':t.status,'record_sha256':t.record_sha256,
                'anchor_shape':anchor.shape,'core_shape':prior['alternative_shape'],'extended_shape':[len(t.rows),len(t.rows[0].cells)],
                'anchor':stats(anchor.cells),'core':stats(core),'extended':stats(pieces),
                'body_bbox':bbox,'envelope_bbox':normalize(t.envelope,w,h),'reference_bbox':ref['bbox'],
                'iou':{'anchor':iou(prior['anchor_bbox'],ref['bbox']),'core':iou(prior['alternative_bbox'],ref['bbox']),'extended':iou(bbox,ref['bbox'])},
                'rows':[{'role':row.role,'cells':[{'column':cell.column,'pieces':[{'fragment':x.fragment,'bbox':normalize(x.bbox,w,h),'glyph_count':len(x.glyph_refs)} for x in cell.pieces]} for cell in row.cells]} for row in t.rows],
                'residuals':[{'fragment':r,'bbox':normalize(frag[r],w,h)} for r in t.residual_fragments],
                'reaction_coverage':[{'id':r['candidate_id'],'coverage':fraction(r['bbox'],bbox)} for r in g['reaction_trace']] if ident=='P002' and t.page==6 else []})
        papers.append({'id':ident,'pages':count,'reconstructions':len(out)})
    need(len(results)==len(old['changes']),'Proposal count drift')
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),'baseline_sha256':pin(BASE),'papers':papers,'results':results,'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
