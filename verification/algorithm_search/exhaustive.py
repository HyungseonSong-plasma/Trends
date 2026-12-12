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
V=ROOT/'rev04e05v/evaluation_plan.json'
U_RESULT=ROOT/'rev04e05u/result.json'
W=ROOT/'rev04e05w/evaluation_plan.json'
V_RESULT=ROOT/'rev04e05v/result.json'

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
def run(root,workers,plan_path=PLAN):
    plan=load(plan_path);old=load(T);cs=enumerate_configs(plan)
    counts=dict(Counter(c['family'] for c in cs))
    need(counts==plan['expected_counts'] and len(cs)==sum(plan['expected_counts'].values()) and len({signature(c) for c in cs})==len(cs),'Registry drift')
    for c in cs:validate(c,plan)
    start=time.perf_counter();pages,refs,pins,baseline=prepare(root,include_structure=plan_path==W);prep=time.perf_counter()-start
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
        u_replays=[]
        if plan_path in (V,W):
            u=load(U_RESULT)
            need(len(u['shortlist'])==22,'U scope drift')
            for s in u['shortlist']:
                r=by_signature[signature(s['config'])]
                need(r['config']==s['config'],'U ID drift')
                need(all(r[k]==v for k,v in s['train'].items()),'U train replay drift')
                chosen[r['config']['id']]=r;u_replays.append((r['config']['id'],s['exposed_check']))
        v_replays=[]
        if plan_path==W:
            old_v=load(V_RESULT)
            need(len(old_v['shortlist'])==plan['v_representatives'],'V scope drift')
            for s in old_v['shortlist']:
                r=by_signature[signature(s['config'])]
                need(r['config']==s['config'] and all(r[k]==v for k,v in s['train'].items()),'V train drift')
                chosen[r['config']['id']]=r;v_replays.append((r['config']['id'],s['exposed_check']))
        selected=[chosen[k] for k in sorted(chosen)]
        checks=list(pool.map(trial,[(r['config'],'exposed_check') for r in selected],chunksize=4))
    check_by={r['config']['id']:r for r in checks}
    for i,old_check in replays:need(json.loads(json.dumps(stable(check_by[i])))==stable(old_check),'Frozen T check drift')
    for i,expected in u_replays:need(all(check_by[i][k]==v for k,v in expected.items()),'U check replay drift')
    for i,expected in v_replays:need(all(check_by[i][k]==v for k,v in expected.items()),'V check replay drift')
    extra={'u_replayed':len(u_replays),'work_units':{'hierarchical':'initial within-column pair checks','xy_cut':'projection interval checks','other':'pair checks'}} if plan_path in (V,W) else {}
    if plan_path==W:
        from .math_structure import analyze
        from collections import Counter as Counts
        traces=[]
        for r in selected:
            c=r['config']
            if c['family']!='math_structure':continue
            counts_by_kind=Counts();proposals=[]
            for page in pages:
                out,_,evidence=analyze(page,c)
                for ids,box,glyphs in out:
                    relations=[{'type':kind,'line_refs':[page.lines[i].ref for i in rs]} for kind,rs in evidence[ids]]
                    counts_by_kind.update(x['type'] for x in relations)
                    proposals.append({'paper':page.paper,'page':page.page,'line_refs':[page.lines[i].ref for i in ids],'bbox':box,'glyph_refs':sorted(glyphs),'relations':relations})
            traces.append({'config_id':c['id'],'relation_counts':dict(counts_by_kind),'proposals':proposals})
        extra.update(v_replayed=len(v_replays),structure_traces=traces)
        extra['work_units']['math_structure']='relation pair checks'
    return {**extra,'revision':plan['revision'],'scope':'DEVELOPMENT_DRAFT_ONLY','plan_sha256':pin(plan_path),'holdout':'NOT_EVALUATED',
        'approval':'NOT_EVALUATED','default_changed':False,'baseline':baseline,'counts':counts,'trials':rows,'source_pins':pins,
        'prepared_pages':len(pages),'parse_count':len({p.paper for p in pages}),'workers':workers,'preparation_seconds':prep,
        'search_seconds':time.perf_counter()-start,'front':front,'t_replayed':len(replays),
        'shortlist':[{'train':r,'exposed_check':s} for r,s in zip(selected,checks,strict=True)]}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--workers',type=int,choices=(1,2,4),default=2);p.add_argument('--revision',choices=('U','V','W'),default='U');a=p.parse_args()
    r=run(a.pdf_root,a.workers,{'U':PLAN,'V':V,'W':W}[a.revision])
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,indent=2,sort_keys=True,allow_nan=False)
    summary={k:v for k,v in r.items() if k not in ('trials','source_pins','shortlist','structure_traces')}
    summary['shortlist']=[{'config':s['train']['config'],'train':{k:s['train'][k] for k in ('discovery','safe_additive','work','lost','recovered')},
        'exposed_check':{k:s['exposed_check'][k] for k in ('discovery','safe_additive','work','lost','recovered')}} for s in r['shortlist']]
    if 'structure_traces' in r:summary['structure_counts']=[{'config_id':x['config_id'],'relation_counts':x['relation_counts'],'proposals':len(x['proposals'])} for x in r['structure_traces']]
    print(json.dumps(summary,sort_keys=True))
if __name__=='__main__':main()
