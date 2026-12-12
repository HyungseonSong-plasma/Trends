"""Evaluate simultaneous review preferences against immutable O diagnostic."""
import argparse,json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,match,summarize
from verification.reference_review import inputs,normalize
from verification.equation_label_seeds_probe import evaluate as replay
from verification.equation_regression_trace import compact
PLAN=ROOT/'rev04e05q'/'evaluation_plan.json'
O=ROOT/'rev04e05o'/'result.json'
E=ROOT/'rev04e05e'/'result.json'

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.equation_containment import reconcile_containing_equations,_object
    from document.equation_label_seeds import detect_label_centered_seeds
    frozen=load(O)['diagnostic'];need(json.loads(canonical(replay(root)))==frozen,'Exact O replay drift')
    manifest,pages=inputs();sources={p['id']:p['source_sha256'] for p in load(E)['diagnostic']['papers']}
    prior={(r['paper'],r['page']):r for r in frozen['rows']};old_seeds={d['candidate_id']:d for d in frozen['decisions']}
    papers=[];rows=[];decisions=[]
    def cid(ident,k):return f'{ident}-'+('equation' if k.kind=='legacy' else k.kind)+f'-{k.index}'
    for ident,name,role,count,size,sha in manifest['papers']:
        path=root/name;need(role in ('development','regression') and path.stat().st_size==size and pin(path)==sha,'PDF drift')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count drift')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();need(before==sources[ident],'Source drift')
        args=doc,raw,conf,e;r=reconcile_containing_equations(*args)
        need(r.baseline==detect_label_centered_seeds(*args) and r==reconcile_containing_equations(*args) and source()==before,'Baseline or determinism drift')
        need(len(r.original)==len(r.preferred) and len(set(r.preferred))==len(r.preferred),'Queue cardinality drift')
        snap=e.verify(doc,raw,conf,_snapshot=True)
        by_page={p.number:(p,rec,s) for p,rec,s in zip(raw,snap.pages,snap.manifest['page_sha256'],strict=True)}
        for d in r.decisions:
            seed=r.baseline.decisions[d.seed_index];id=f'{ident}-label-seed-{d.seed_index}'
            need(seed.disposition==old_seeds[id]['disposition'],'O seed drift')
            info={'paper':ident,'page':seed.page,'seed_id':id,'label':seed.label,'disposition':d.disposition,
                'target_id':cid(ident,d.target) if d.target else None,'added_refs':d.added_refs,
                'reviewed':old_seeds[id]['reviewed']}
            if d.disposition=='PREFERRED_REVIEW':
                old=_object(r.baseline,d.target);new=seed.proposal
                a={g.ref:g for p in old.parts for g in p.glyphs};b={g.ref:g for p in new.parts for g in p.glyphs}
                need(a.keys()<b.keys() and all(a[k]==b[k] for k in a) and set(d.added_refs)==b.keys()-a.keys(),'Source containment drift')
                info.update({'old_label':old.label,'before_glyphs':len(a),'after_glyphs':len(b),'added_nonblank':sum(bool(b[k].text.strip()) for k in d.added_refs)})
            decisions.append(info)
        papers.append({'id':ident,'pages':count,'original_count':len(r.original),'preferred_count':len(r.preferred),'dispositions':dict(Counter(d.disposition for d in r.decisions))})
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];p,rec,s=by_page[n];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame drift')
            refs=[o for o in page['objects'] if o['kind']=='equation']
            def pool(keys):
                out=[]
                # Preserve O ordering for unchanged matches, append preferred
                # seeds in seed index order (matching is order-sensitive).
                for k in sorted(keys,key=lambda k:({'legacy':0,'prototype':1,'label-seed':2}[k.kind],k.index)):
                    o=_object(r.baseline,k)
                    if o.page!=n:continue
                    out.append({'object_id':cid(ident,k),'page':n,'bbox':normalize(o.bbox,w,h),'label':o.label} if k.kind=='label-seed'
                        else compact(o,k.index,ident,k.kind,p,rec,s,doc,w,h))
                return out
            b=match(refs,pool(r.original));a=match(refs,pool(r.preferred))
            need(json.loads(canonical(b))==prior[ident,n]['after'],'O queue drift')
            rows.append({'paper':ident,'page':n,'before':b,'after':a})
    need(len(rows)==21,'Scope drift')
    metrics={k:summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}) for k in ('before','after')}
    b={m['reference_id'] for r in rows for m in r['before']['matches']};a={m['reference_id'] for r in rows for m in r['after']['matches']}
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),'baseline_sha256':pin(O),'papers':papers,
        'decisions':decisions,'rows':rows,'metrics':metrics,'recovered':sorted(a-b),'lost':sorted(b-a),'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
