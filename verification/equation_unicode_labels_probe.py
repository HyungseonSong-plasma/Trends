"""Compare alias-only additive proposals to the frozen Q review queue."""
import argparse,json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,match,summarize,iou
from verification.reference_review import inputs,normalize
from verification.equation_regression_trace import compact
from verification.equation_containment_probe import evaluate as replay
PLAN=ROOT/'rev04e05r'/'evaluation_plan.json'
Q=ROOT/'rev04e05q'/'result.json'
E=ROOT/'rev04e05e'/'result.json'
P=ROOT/'rev04e05p'/'result.json'

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.equation_unicode_labels import inspect_unicode_labels,alias_label
    from document.equation_containment import reconcile_containing_equations,_object
    frozen=load(Q)['diagnostic']
    need(json.loads(canonical(replay(root)))==frozen,'Exact Q replay drift')
    manifest,pages=inputs();sources={p['id']:p['source_sha256'] for p in load(E)['diagnostic']['papers']}
    prior={(r['paper'],r['page']):r for r in frozen['rows']}
    targets={x['id'] for x in load(P)['summary']['starred_literal_observations']}
    papers=[];rows=[];decisions=[];target_trace=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        path=root/name;need(role in ('development','regression') and path.stat().st_size==size and pin(path)==sha,'PDF drift')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page drift')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();need(before==sources[ident],'Source drift')
        args=doc,raw,conf,e;r=inspect_unicode_labels(*args)
        need(r.baseline==reconcile_containing_equations(*args) and r==inspect_unicode_labels(*args) and source()==before,'Baseline or determinism drift')
        snap=e.verify(doc,raw,conf,_snapshot=True)
        by_page={p.number:(p,rec,s) for p,rec,s in zip(raw,snap.pages,snap.manifest['page_sha256'],strict=True)}
        extras=[]
        local=[]
        for i,d in enumerate(r.decisions):
            p,rec,s=by_page[d.page];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            bi,li=d.label_ref;line=rec['detail']['blocks'][bi]['lines'][li]
            literal=''.join(ch['c'] for sp in line['spans'] for ch in sp['chars'])
            need(alias_label(literal)==d.label,'Literal alias drift')
            q=d.proposal;cid=f'{ident}-unicode-seed-{i}'
            info={'paper':ident,'page':d.page,'candidate_id':cid,'label':d.label,'literal':literal.strip(),
                'label_ref':d.label_ref,'disposition':d.disposition,'neighborhood':d.neighborhood,
                'legacy_conflicts':d.legacy_conflicts,'prototype_conflicts':d.prototype_conflicts,'competing_labels':d.competing_labels,
                'reviewed':any(x['id']==ident and x['page']==d.page for x in pages),'record_sha256':s}
            if q:
                label,=[part for part in q.parts if part.role=='LABEL']
                need(label.text==literal and label.line_ref==d.label_ref and q.label==d.label,'Source label mutation')
                gs=[g for part in q.parts for g in part.glyphs];need(len(gs)==len({g.ref for g in gs}),'Duplicate glyph')
                for g in gs:
                    bi,li,si,ci=g.ref;ch=rec['detail']['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]
                    need((g.text,g.bbox,g.origin)==(ch['c'],tuple(ch['bbox']),tuple(ch['origin'])),'Glyph drift')
                info.update({'bbox':normalize(q.bbox,w,h),'glyph_count':len(gs),'line_refs':[part.line_ref for part in q.parts]})
                if d.disposition=='NEW_REVIEW':extras.append({'object_id':cid,'page':d.page,'bbox':info['bbox'],'label':d.label})
            decisions.append(info);local.append(info)
        papers.append({'id':ident,'pages':count,'dispositions':dict(Counter(d.disposition for d in r.decisions)),'added':len(extras)})
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];p,rec,s=by_page[n];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame drift')
            refs=[o for o in page['objects'] if o['kind']=='equation'];base=[]
            for k in sorted(r.baseline.preferred,key=lambda k:({'legacy':0,'prototype':1,'label-seed':2}[k.kind],k.index)):
                o=_object(r.baseline.baseline,k)
                if o.page!=n:continue
                base.append({'object_id':f'{ident}-label-seed-{k.index}','page':n,'bbox':normalize(o.bbox,w,h),'label':o.label} if k.kind=='label-seed'
                    else compact(o,k.index,ident,k.kind,p,rec,s,doc,w,h))
            b=match(refs,base);a=match(refs,base+[x for x in extras if x['page']==n])
            need(json.loads(canonical(b))==prior[ident,n]['after'],'Q queue drift')
            rows.append({'paper':ident,'page':n,'before':b,'after':a})
            for ref in refs:
                if ref['object_id'] in targets:
                    ds=[dict(d,iou=iou(d['bbox'],ref['bbox']) if 'bbox' in d else None) for d in local if d['page']==n and d['label']==ref['label']]
                    target_trace.append({'reference_id':ref['object_id'],'label':ref['label'],'decisions':ds})
    need(len(rows)==21 and {t['reference_id'] for t in target_trace}==targets,'Scope drift')
    metrics={k:summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}) for k in ('before','after')}
    b={m['reference_id'] for r in rows for m in r['before']['matches']};a={m['reference_id'] for r in rows for m in r['after']['matches']}
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),'baseline_sha256':pin(Q),
        'papers':papers,'decisions':decisions,'target_trace':target_trace,'rows':rows,'metrics':metrics,'recovered':sorted(a-b),'lost':sorted(b-a),'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
