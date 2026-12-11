"""Text-free metadata structure report against the frozen completion."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,iou
from verification.reference_review import inputs,normalize
PLAN=ROOT/'rev04e05k'/'evaluation_plan.json'
BASE=ROOT/'rev04e05j'/'result.json'
G=ROOT/'rev04e05g'/'result.json'

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.table_completion import complete_table_fragments
    from document.table_structure import inspect_table_structure
    manifest,pages=inputs();old=load(BASE)['diagnostic'];g=load(G)['diagnostic']
    sources={p['id']:p['source_sha256'] for p in g['papers']};results=[];papers=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'Source mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count mismatch')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();need(before==sources[ident],'Source drift')
        args=doc,raw,conf,e;out=inspect_table_structure(*args)
        need(tuple(x.completion for x in out)==complete_table_fragments(*args),'J API drift')
        need(out==inspect_table_structure(*args) and source()==before,'Mutation or nondeterminism')
        snap=e.verify(doc,raw,conf,_snapshot=True)
        for r in out:
            comp=r.completion;t=comp.baseline;i=next(i for i,p in enumerate(raw) if p.number==t.page);record=snap.pages[i];p=raw[i]
            need(t.record_sha256==snap.manifest['page_sha256'][i] and t.raw_sha256==record['raw_sha256'] and t.detail_sha256==record['detail_sha256'],'Source binding drift')
            prior=next(x for x in old['results'] if x['paper']==ident and x['page']==t.page)
            x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            frag={tuple(f['source']):tuple(f['bbox']) for f in record['fragments']}
            ledger=[dict(asdict(d),bbox=normalize(frag[d.fragment],w,h)) for d in comp.ledger]
            need(json.loads(canonical(ledger))==prior['ledger'],'Frozen J ledger drift')
            body=[p for row in t.rows for c in row.cells for p in c.pieces]+[a.piece for a in comp.additions]
            meta=[x.piece for x in (*r.headers,*r.groups)]
            pieces=body+meta;glyphs=[g for p in pieces for g in p.glyph_refs]
            need(len(glyphs)==len(set(glyphs)) and len({p.fragment for p in pieces})==len(pieces),'Duplicate ownership')
            need(len(body)==prior['after_fragments'] and len({g for p in body for g in p.glyph_refs})==prior['after_glyphs'],'Body drift')
            residual={d.fragment for d in comp.ledger if d.disposition=='UNRESOLVED_IN_ENVELOPE'}
            need({p.fragment for p in meta}|set(r.unresolved)==residual and not {p.fragment for p in meta}&set(r.unresolved),'Residual partition drift')
            def glyph_text(refs):
                return ''.join(record['detail']['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]['c'] for bi,li,si,ci in refs)
            for p in pieces:
                need(p.bbox==frag[p.fragment] and glyph_text(p.glyph_refs)==p.native_text,'Native source drift')
            for x in r.headers:
                need(set(x.unit_glyph_refs)<=set(x.piece.glyph_refs) and (x.unit_literal is None and not x.unit_glyph_refs or glyph_text(x.unit_glyph_refs)==x.unit_literal),'Unit source drift')
            def info(x):
                return {'fragment':x.piece.fragment,'bbox':normalize(x.piece.bbox,w,h),'glyph_count':len(x.piece.glyph_refs),'status':x.status}
            refpage=next(x for x in pages if x['id']==ident and x['page']==t.page)
            ref=next(x for x in refpage['objects'] if x['kind']=='table')
            bbox=normalize(r.structure_bbox,w,h)
            results.append({'paper':ident,'page':t.page,'record_sha256':t.record_sha256,'body_fragments':len(body),'body_glyphs':prior['after_glyphs'],
                'headers':[dict(info(x),columns=x.columns,unit_present=x.unit_literal is not None,unit_glyph_refs=x.unit_glyph_refs) for x in r.headers],
                'groups':[dict(info(x),rows=x.rows) for x in r.groups],
                'unresolved':r.unresolved,'outside_unassigned':sum(d.disposition=='UNASSIGNED_OUTSIDE_ENVELOPE' for d in comp.ledger),
                'assigned_fragments':len(pieces),'distinct_glyphs':len(set(glyphs)),'structure_bbox':bbox,'iou':iou(bbox,ref['bbox'])})
        papers.append({'id':ident,'pages':count,'reports':len(out)})
    need(len(results)==len(old['results']),'Scope drift')
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),'baseline_sha256':pin(BASE),'papers':papers,'results':results,'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
