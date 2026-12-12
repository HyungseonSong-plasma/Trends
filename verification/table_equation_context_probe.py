"""Replay frozen corpus and quantify review-only source ownership effects."""
import argparse,json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,match,summarize
from verification.reference_review import inputs
from verification.equation_regression_trace import compact

PLAN=ROOT/'rev04e05m'/'evaluation_plan.json'
E=ROOT/'rev04e05e'/'result.json'
F=ROOT/'rev04e05f'/'result.json'
L=ROOT/'rev04e05l'/'result.json'

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.table_equation_context import reconcile_table_equations
    manifest,pages=inputs();old=load(E)['diagnostic'];trace=load(F)['trace'];exports=load(L)['diagnostic']
    prior={p['id']:p for p in old['papers']}
    prior_rows={(r['paper'],r['page']):r for r in old['rows']}
    target={r['candidate_id'] for r in trace['unmatched'] if r['paper']=='P002' and r['page']==6}
    need(len(target)==12,'Target drift')
    papers=[];rows=[];decisions=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'PDF mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count mismatch')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();need(before==prior[ident]['source_sha256'],'Source drift')
        args=doc,raw,conf,e;r=reconcile_table_equations(*args)
        need(r==reconcile_table_equations(*args) and source()==before,'Mutation or nondeterminism')
        need(digest(canonical([asdict(o) for o in r.legacy]))==prior[ident]['performance']['legacy']['result_sha256'],'Legacy drift')
        need(digest(canonical(asdict(r.prototype)))==prior[ident]['performance']['prototype']['result_sha256'],'Prototype drift')
        need(list(r.table_sha256)==[x['export_sha256'] for x in exports['results'] if x['paper']==ident],'Table export drift')
        need(len(r.decisions)==len(r.prototype.candidates) and [d.candidate_index for d in r.decisions]==list(range(len(r.decisions))),'Incomplete decisions')
        snap=e.verify(doc,raw,conf,_snapshot=True)
        by_page={p.number:(p,rec,s) for p,rec,s in zip(raw,snap.pages,snap.manifest['page_sha256'],strict=True)}
        for d,o in zip(r.decisions,r.prototype.candidates,strict=True):
            decisions.append({'paper':ident,'page':o.page,'candidate_id':f'{ident}-prototype-{d.candidate_index}',**asdict(d)})
        papers.append({'id':ident,'pages':count,'legacy':len(r.legacy),'prototype':len(r.prototype.candidates),
            'dispositions':dict(Counter(d.disposition for d in r.decisions))})
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];p,rec,s=by_page[n];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame mismatch')
            refs=[o for o in page['objects'] if o['kind']=='equation'];oldrow=prior_rows[ident,n]
            lc=[compact(o,i,ident,'legacy',p,rec,s,doc,w,h) for i,o in enumerate(r.legacy) if o.page==n]
            pc={i:compact(o,i,ident,'prototype',p,rec,s,doc,w,h) for i,o in enumerate(r.prototype.candidates) if o.page==n}
            need(lc==oldrow['legacy']['candidates'] and list(pc.values())==oldrow['prototype']['candidates'] and refs==oldrow['references'],'Stored fields drift')
            keep=[i for i in pc if r.decisions[i].disposition!='TABLE_CELL_REVIEW']
            queue=[i for i in pc if not r.decisions[i].legacy_conflicts]
            pools={'legacy':lc,'prototype':list(pc.values()),'context_retained':[pc[i] for i in keep],
                'queue_before':lc+[pc[i] for i in queue],'queue_after':lc+[pc[i] for i in queue if i in keep]}
            rows.append({'paper':ident,'page':n,**{k:match(refs,v) for k,v in pools.items()}})
    modes=('legacy','prototype','context_retained','queue_before','queue_after')
    metrics={k:summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}) for k in modes}
    redirected={d['candidate_id'] for d in decisions if d['disposition']=='TABLE_CELL_REVIEW'}
    def delta(a,b):
        before={m['reference_id'] for r in rows for m in r[a]['matches']};after={m['reference_id'] for r in rows for m in r[b]['matches']}
        return {'lost':sorted(before-after),'recovered':sorted(after-before)}
    need(len(rows)==21 and len(decisions)==84,'Scope drift')
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),
        'papers':papers,'decisions':decisions,'rows':rows,'metrics':metrics,'target_ids':sorted(target),
        'target_redirected':sorted(target&redirected),'target_remaining':sorted(target-redirected),
        'other_redirected':sorted(redirected-target),'prototype_delta':delta('prototype','context_retained'),
        'queue_delta':delta('queue_before','queue_after'),'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
