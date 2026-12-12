"""Seeded Monte Carlo experiment; train shortlist, then exposed check only."""
import argparse,json,time,os,hashlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from collections import Counter
from .search import configs,generate,additions,pareto
from .cache import prepare
from verification.reference_localization import ROOT,load,pin,need,match,summarize
from verification.reference_review import normalize

PLAN=ROOT/'rev04e05t/evaluation_plan.json'
_STATE=None
def init(pages,refs,train,check):
    global _STATE
    _STATE=pages,refs,train,check

def evaluate(task,*,generator=generate):
    c,split=task;pages,refs,train,check=_STATE;ids=train if split=='train' else check
    total={'discovery':Counter(),'safe_additive':Counter(),'baseline':Counter()}
    per={};work=0;start=time.perf_counter();lost=[];recovered=[]
    for page in pages:
        if page.paper not in ids:continue
        reference=refs[page.paper,page.page]
        proposals,w=generator(page,c);work+=w
        def candidate(p):return {'object_id':f'{page.paper}-{page.page}-search-'+','.join(map(str,p[0])),'bbox':normalize(p[1],page.width,page.height)}
        baseline=[{'object_id':i,'bbox':b} for i,b in page.baseline]
        before=match(reference,baseline);after=match(reference,baseline+[candidate(p) for p in additions(page,proposals)])
        b={m['reference_id'] for m in before['matches']};a={m['reference_id'] for m in after['matches']}
        lost.extend(sorted(b-a));recovered.extend(sorted(a-b))
        res={'discovery':match(reference,[candidate(p) for p in proposals]),'safe_additive':after,'baseline':before}
        for kind,val in res.items():
            counts={k:val[k] for k in ('tp','fp','fn')};total[kind].update(counts)
            per.setdefault(page.paper,{}).setdefault(kind,Counter()).update(counts)
    return {'config':c,'split':split,**{k:summarize(dict(v)) for k,v in total.items()},'work':work,
        'paper_counts':per,'lost':sorted(lost),'recovered':sorted(recovered),'seconds':time.perf_counter()-start}

def run(root,workers):
    plan=load(PLAN);start=time.perf_counter();pages,refs,pins,baseline=prepare(root);prep=time.perf_counter()-start
    train,check=set(plan['train']),set(plan['exposed_check'])
    need(not train&check and train|check=={p.paper for p in pages},'Invalid split')
    cs=configs(plan);need(len(cs)==plan['trials'] and len({json.dumps({k:v for k,v in c.items() if k!='id'},sort_keys=True) for c in cs})==len(cs),'Duplicate configuration')
    start=time.perf_counter()
    with ProcessPoolExecutor(max_workers=workers,initializer=init,initargs=(pages,refs,train,check)) as pool:
        rows=list(pool.map(evaluate,[(c,'train') for c in cs],chunksize=4))
        front=pareto(rows)
        ranked=sorted(front,key=lambda r:(-r['discovery']['tp'],r['discovery']['fp'],r['work'],r['config']['id']))
        # Distinct objective vectors, with deterministic representative; no check-set use.
        chosen=[];seen=set()
        for r in ranked:
            key=(r['discovery']['tp'],r['discovery']['fp'],r['work'])
            if key in seen:continue
            seen.add(key);chosen.append(r)
            if len(chosen)==plan['shortlist_limit']:break
        evaluated=list(pool.map(evaluate,[(r['config'],'exposed_check') for r in chosen],chunksize=1))
    elapsed=time.perf_counter()-start
    return {'revision':plan['revision'],'plan_sha256':pin(PLAN),'scope':'DEVELOPMENT_DRAFT_ONLY','approval':'NOT_EVALUATED',
        'holdout':'NOT_EVALUATED','source_pins':pins,'baseline':baseline,'parse_count':len({p.paper for p in pages}),
        'prepared_pages':len(pages),'workers':workers,'preparation_seconds':prep,'search_seconds':elapsed,
        'family_counts':dict(Counter(c['family'] for c in cs)),'trials':rows,'pareto_ids':[r['config']['id'] for r in front],
        'shortlist':[{'train':r,'exposed_check':s} for r,s in zip(chosen,evaluated,strict=True)],'default_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--workers',type=int,choices=(1,2,4),default=2);a=p.parse_args()
    r=run(a.pdf_root,a.workers)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ('source_pins','trials')},sort_keys=True))
if __name__=='__main__':main()
