"""Compare S2 disjoint review proposals to Q, preserving R evidence."""
import argparse,json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,match,summarize,iou
from verification.reference_review import inputs,normalize
from verification.equation_regression_trace import compact
from verification.equation_multiline_trace import evaluate as trace_replay
from document.equation_containment import _object

PLAN=ROOT/'rev04e05s2'/'evaluation_plan.json'
Q=ROOT/'rev04e05q'/'result.json'
R=ROOT/'rev04e05r'/'result.json'
E=ROOT/'rev04e05e'/'result.json'

def evaluate(root,*,observe=None):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.equation_multiline_components import inspect_multiline_components
    from document.equation_unicode_labels import inspect_unicode_labels
    # The prior diagnostic independently checks Q match records and R alias decisions.
    prior=trace_replay(root)
    need(prior['label_states']=={'UNIQUE':14,'UNNUMBERED':1} and prior['alias_decisions_replayed']==15,'S1 replay drift')
    q=load(Q)['diagnostic'];manifest,pages=inputs()
    sources={p['id']:p['source_sha256'] for p in load(E)['diagnostic']['papers']}
    frozen={(r['paper'],r['page']):r['after'] for r in q['rows']}
    rows=[];decisions=[];papers=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        path=root/name;need(role in ('development','regression') and path.stat().st_size==size and pin(path)==sha,'PDF drift')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page drift')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        need(source()==sources[ident],'Source drift')
        args=(doc,raw,conf,e);r=inspect_multiline_components(*args)
        need(r.baseline==inspect_unicode_labels(*args) and r==inspect_multiline_components(*args),'Baseline or determinism drift')
        snap=e.verify(doc,raw,conf,_snapshot=True)
        by_page={p.number:(p,rec,s) for p,rec,s in zip(raw,snap.pages,snap.manifest['page_sha256'],strict=True)}
        if observe is not None:observe(ident,raw,r)
        extras=[];local=[]
        for i,d in enumerate(r.decisions):
            p,rec,s=by_page[d.page];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            o=d.proposal;cid=f'{ident}-component-{i}'
            row={'paper':ident,'page':d.page,'candidate_id':cid,'label':d.label,'label_ref':d.label_ref,
                'disposition':d.disposition,'neighborhood':d.neighborhood,'record_sha256':s,
                'legacy_conflicts':d.legacy_conflicts,'prototype_conflicts':d.prototype_conflicts,'competing_labels':d.competing_labels}
            if o:
                gs=[g for part in o.parts for g in part.glyphs]
                need(len(gs)==len({g.ref for g in gs}),'Duplicate glyph')
                for g in gs:
                    bi,li,si,ci=g.ref;ch=rec['detail']['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]
                    need((g.text,g.bbox,g.origin)==(ch['c'],tuple(ch['bbox']),tuple(ch['origin'])),'Glyph drift')
                row.update({'bbox':normalize(o.bbox,w,h),'glyph_count':len(gs),'line_refs':[part.line_ref for part in o.parts]})
                if d.disposition=='NEW_REVIEW':extras.append({'object_id':cid,'page':d.page,'bbox':row['bbox'],'label':d.label})
            local.append(row);decisions.append(row)
        papers.append({'id':ident,'pages':count,'dispositions':dict(Counter(x['disposition'] for x in local)),'added':len(extras)})
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];p,rec,s=by_page[n];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame drift')
            refs=[o for o in page['objects'] if o['kind']=='equation'];base=[]
            baseline=r.baseline.baseline
            for k in sorted(baseline.preferred,key=lambda k:({'legacy':0,'prototype':1,'label-seed':2}[k.kind],k.index)):
                o=_object(baseline.baseline,k)
                if o.page!=n:continue
                base.append({'object_id':f'{ident}-label-seed-{k.index}','page':n,'bbox':normalize(o.bbox,w,h),'label':o.label} if k.kind=='label-seed'
                    else compact(o,k.index,ident,k.kind,p,rec,s,doc,w,h))
            before=match(refs,base);need(json.loads(canonical(before))==frozen[ident,n],'Q queue drift')
            after=match(refs,base+[x for x in extras if x['page']==n])
            missed=[]
            for ref in refs:
                if ref['object_id'] not in before['unmatched_references']:continue
                missed.append({'reference_id':ref['object_id'],'alternatives':[{'candidate_id':d['candidate_id'],
                    'iou':iou(d['bbox'],ref['bbox']),'disposition':d['disposition']} for d in local if d['page']==n and d['label']==ref['label'] and 'bbox' in d]})
            rows.append({'paper':ident,'page':n,'before':before,'after':after,'missed_alternatives':missed})
        need(source()==sources[ident],'Source mutation')
    need(len(rows)==21,'Scope drift')
    metrics={k:summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}) for k in ('before','after')}
    b={m['reference_id'] for r in rows for m in r['before']['matches']};a={m['reference_id'] for r in rows for m in r['after']['matches']}
    return {'revision':'REV-04E-05S2','approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY',
        'plan_sha256':pin(PLAN),'amendment_sha256':pin(PLAN.parent/'amendment.json'),'fixture_sha256':pin(PLAN.parent/'fixtures_corrected.json'),'q_sha256':pin(Q),'r_sha256':pin(R),'papers':papers,'decisions':decisions,'rows':rows,
        'dispositions':dict(Counter(d['disposition'] for d in decisions)),'metrics':metrics,'recovered':sorted(a-b),'lost':sorted(b-a),'default_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ('decisions','rows')},sort_keys=True))
    print(json.dumps({'missed_alternatives':[x for row in r['rows'] for x in row['missed_alternatives']]},sort_keys=True))
if __name__=='__main__':main()
