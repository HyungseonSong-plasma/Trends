"""Run canonical export without publishing source text."""
import argparse,json
from dataclasses import asdict
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need
from verification.reference_review import inputs
PLAN=ROOT/'rev04e05l'/'evaluation_plan.json'
BASE=ROOT/'rev04e05k'/'result.json'
G=ROOT/'rev04e05g'/'result.json'

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.table_export import export_tables,verify_table_export
    manifest,_=inputs();old=load(BASE)['diagnostic'];g=load(G)['diagnostic']
    sources={p['id']:p['source_sha256'] for p in g['papers']};results=[];papers=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'Source mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count mismatch')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();need(before==sources[ident],'Source drift')
        args=doc,raw,conf,e;out=export_tables(*args)
        need(out==export_tables(*args) and source()==before,'Mutation or nondeterminism')
        for serialized in out:
            r=verify_table_export(serialized,*args);need(canonical(r)==serialized,'Canonical round trip drift')
            prior=next(x for x in old['results'] if x['paper']==ident and x['page']==r['source']['page'])
            body=[p for row in r['rows'] for cell in row['cells'] for p in cell['pieces']]
            meta=[x['piece'] for x in r['headers']+r['groups']]
            pieces=body+meta;glyphs=[tuple(g['ref']) for p in pieces for g in p['glyphs']]
            need(len(body)==prior['body_fragments'] and len(pieces)==prior['assigned_fragments'] and len(glyphs)==len(set(glyphs))==prior['distinct_glyphs'],'K ownership drift')
            need(r['source']['record_sha256']==prior['record_sha256'],'K record drift')
            need([x['columns'] for x in r['headers']]==[x['columns'] for x in prior['headers']] and [x['rows'] for x in r['groups']]==[x['rows'] for x in prior['groups']],'K metadata drift')
            need([x['unit_glyph_refs'] for x in r['headers']]==[x['unit_glyph_refs'] for x in prior['headers']],'K unit refs drift')
            tampered=json.loads(serialized);tampered['rows'][0]['cells'][0]['pieces'][0]['native_text']+='X'
            try:verify_table_export(canonical(tampered),*args)
            except ValueError:pass
            else:raise ValueError('Tampered export accepted')
            results.append({'paper':ident,'filename':name,'pdf_sha256':sha,'source':r['source'],'shape':r['shape'],
                'headers':len(r['headers']),'groups':len(r['groups']),'units':sum(h['unit_literal'] is not None for h in r['headers']),
                'fragments':len(pieces),'glyphs':len(glyphs),'ledger_entries':len(r['fragment_ledger']),
                'bytes':len(serialized.encode('utf-8')),'export_sha256':digest(serialized),'round_trip':'PASS','tamper_rejected':True})
        papers.append({'id':ident,'pages':count,'exports':len(out)})
    need(len(results)==len(old['results']),'Scope drift')
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),'baseline_sha256':pin(BASE),'papers':papers,'results':results,'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
