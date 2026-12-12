"""Exhaustive conditional registry; Pareto selection on train only."""
import argparse,json,time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from .registry import enumerate_configs,signature,validate,dispatch
from .runner import init,evaluate
from .cache import prepare
from verification.reference_localization import ROOT,load,pin,need

PLAN=ROOT/'rev04e05u/evaluation_plan.json'
T=ROOT/'rev04e05t/result.json'

def trial(task):return evaluate(task,generator=dispatch)

def representatives(rows,objective):
    valid=[r for r in rows if objective!='safe_additive' or not r['lost']]
    vectors={}
    for r in valid:
        v=(r[objective]['tp'],r[objective]['fp'])
        if v not in vectors or (r['work'],r['config']['id'])<(vectors[v]['work'],vectors[v]['config']['id']):vectors[v]=r
    return [r for (tp,fp),r in sorted(vectors.items(),key=lambda x:(-x[0][0],x[0][1]))
        if not any(t>=tp and f<=fp and (t,f)!=(tp,fp) for t,f in vectors)]

def stable(r):
    return {k:v for k,v in r.items() if k not in ('config','seconds')}
def run(root,workers):
    plan=load(PLAN);old=load(T);cs=enumerate_configs(plan)
    counts=dict(Counter(c['family'] for c in cs))
    need(counts==plan['expected_counts'] and len(cs)==3888 and len({signature(c) for c in cs})==len(cs),'Registry drift')
    for c in cs:validate(c,plan)
    start=time.perf_counter();pages,refs,pins,baseline=prepare(root);prep=time.perf_counter()-start
    train,check=set(plan['train']),set(plan['exposed_check'])
    need(not train&check and train|check=={p.paper for p in pages},'Split drift')
    start=time.perf_counter()
    with ProcessPoolExecutor(max_workers=workers,initializer=init,initargs=(pages,refs,train,check)) as pool:
        rows=list(pool.map(trial,[(c,'train') for c in cs],chunksize=16))
        chosen={};front={}
        for family in counts:
            family_rows=[r for r in rows if r['config']['family']==family]
            front[family]={}
            for objective in ('discovery','safe_additive'):
                reps=representatives(family_rows,objective)
                front[family][objective]=[r['config']['id'] for r in reps]
                chosen.update((r['config']['id'],r) for r in reps)
        by_signature={signature(r['config']):r for r in rows};replays=[]
        for pair in old['shortlist']:
            r=by_signature[signature(pair['train']['config'])]
            need(json.loads(json.dumps(stable(r)))==stable(pair['train']),'Frozen T train drift')
            chosen[r['config']['id']]=r;replays.append((r['config']['id'],pair['exposed_check']))
        selected=[chosen[k] for k in sorted(chosen)]
        checks=list(pool.map(trial,[(r['config'],'exposed_check') for r in selected],chunksize=4))
    check_by={r['config']['id']:r for r in checks}
    for i,old_check in replays:need(json.loads(json.dumps(stable(check_by[i])))==stable(old_check),'Frozen T check drift')
    return {'revision':plan['revision'],'scope':'DEVELOPMENT_DRAFT_ONLY','plan_sha256':pin(PLAN),'holdout':'NOT_EVALUATED',
        'approval':'NOT_EVALUATED','default_changed':False,'baseline':baseline,'counts':counts,'trials':rows,'source_pins':pins,
        'prepared_pages':len(pages),'parse_count':len({p.paper for p in pages}),'workers':workers,'preparation_seconds':prep,
        'search_seconds':time.perf_counter()-start,'front':front,'t_replayed':len(replays),
        'shortlist':[{'train':r,'exposed_check':s} for r,s in zip(selected,checks,strict=True)]}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--workers',type=int,choices=(1,2,4),default=2);a=p.parse_args()
    r=run(a.pdf_root,a.workers)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,indent=2,sort_keys=True,allow_nan=False)
    summary={k:v for k,v in r.items() if k not in ('trials','source_pins','shortlist')}
    summary['shortlist']=[{'config':s['train']['config'],'train':{k:s['train'][k] for k in ('discovery','safe_additive','work','lost','recovered')},
        'exposed_check':{k:s['exposed_check'][k] for k in ('discovery','safe_additive','work','lost','recovered')}} for s in r['shortlist']]
    print(json.dumps(summary,sort_keys=True))
if __name__=='__main__':main()
