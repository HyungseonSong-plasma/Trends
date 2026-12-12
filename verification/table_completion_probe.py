"""Replay I and compare source-bound completion with exhaustive fragment ledger."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,iou
from verification.reference_review import inputs,normalize
from verification.equation_regression_trace import fraction
PLAN=ROOT/'rev04e05j'/'evaluation_plan.json'
BASE=ROOT/'rev04e05i'/'result.json'
G=ROOT/'rev04e05g'/'result.json'

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.table_reconstruction import reconstruct_table_alternatives
    from document.table_completion import complete_table_fragments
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
        args=doc,raw,conf,e;out=complete_table_fragments(*args)
        need(tuple(x.baseline for x in out)==reconstruct_table_alternatives(*args),'I API drift')
        need(out==complete_table_fragments(*args) and source()==before,'Mutation or nondeterminism')
        snap=e.verify(doc,raw,conf,_snapshot=True)
        for r in out:
            t=r.baseline;i=next(i for i,p in enumerate(raw) if p.number==t.page);record=snap.pages[i];p=raw[i]
            need(t.record_sha256==snap.manifest['page_sha256'][i] and t.raw_sha256==record['raw_sha256'] and t.detail_sha256==record['detail_sha256'],'Source binding drift')
            prior=next(x for x in old['results'] if x['paper']==ident and x['page']==t.page)
            x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            frag={tuple(f['source']):tuple(f['bbox']) for f in record['fragments']}
            original=[p for row in t.rows for cell in row.cells for p in cell.pieces]
            prior_rows=[{'role':row.role,'cells':[{'column':cell.column,'pieces':[{'fragment':p.fragment,'bbox':normalize(p.bbox,w,h),'glyph_count':len(p.glyph_refs)} for p in cell.pieces]} for cell in row.cells]} for row in t.rows]
            need(json.loads(canonical(prior_rows))==prior['rows'],'Frozen I rows drift')
            pieces=original+[a.piece for a in r.additions];glyphs=[g for p in pieces for g in p.glyph_refs]
            need(len(glyphs)==len(set(glyphs)) and len({p.fragment for p in pieces})==len(pieces),'Duplicate ownership')
            need(len(r.ledger)==len(frag) and {d.fragment for d in r.ledger}==set(frag),'Ledger incomplete')
            need({d.fragment for d in r.ledger if d.disposition in ('BASELINE','ADDED')}=={p.fragment for p in pieces},'Ledger assignment drift')
            for piece in pieces:
                need(piece.bbox==frag[piece.fragment],'Fragment bbox drift')
                chars=[record['detail']['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]['c'] for bi,li,si,ci in piece.glyph_refs]
                need(''.join(chars)==piece.native_text,'Native text drift')
            bbox=normalize(r.body_bbox,w,h)
            results.append({'paper':ident,'page':t.page,'status':r.status,'record_sha256':t.record_sha256,
                'shape':[len(t.rows),len(t.rows[0].cells)],'before_fragments':len(original),'after_fragments':len(pieces),
                'before_glyphs':len({g for p in original for g in p.glyph_refs}),'after_glyphs':len(set(glyphs)),
                'body_bbox':bbox,'iou':iou(bbox,prior['reference_bbox']),
                'additions':[{'row':a.row,'column':a.column,'fragment':a.piece.fragment,'bbox':normalize(a.piece.bbox,w,h),'glyph_refs':a.piece.glyph_refs,'glyph_count':len(a.piece.glyph_refs)} for a in r.additions],
                'ledger_counts':dict(Counter(d.disposition for d in r.ledger)),
                'ledger':[dict(asdict(d),bbox=normalize(frag[d.fragment],w,h)) for d in r.ledger],
                'reaction_coverage':[{'id':x['candidate_id'],'coverage':fraction(x['bbox'],bbox)} for x in g['reaction_trace']] if ident=='P002' and t.page==6 else []})
        papers.append({'id':ident,'pages':count,'reports':len(out)})
    need(len(results)==len(old['results']),'Reconstruction scope drift')
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),'baseline_sha256':pin(BASE),'papers':papers,'results':results,'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
