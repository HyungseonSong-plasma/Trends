"""Exhaustive ensemble search using cached source-bound candidate memberships."""
import argparse,json,time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from verification.algorithm_search.cache import prepare
from verification.algorithm_search.registry import dispatch,enumerate_configs,validate
from verification.algorithm_search.runner import init as init_old,evaluate as evaluate_old
from verification.reference_localization import ROOT,load,pin,need,match,summarize
from verification.reference_review import normalize
from .selection import configurations,prepare_candidates,select,verify_candidate

PLAN=ROOT/'rev04e05x/evaluation_plan.json'
W_PLAN=ROOT/'rev04e05w/evaluation_plan.json'
W_RESULT=ROOT/'rev04e05w/result.json'
_STATE=None
def pagekey(p):return p.paper,p.page
def candidate(page,p):
    return {'object_id':f'{page.paper}-{page.page}-search-'+','.join(map(str,p[0])),
        'bbox':normalize(p[1],page.width,page.height)}

def prepare_pool(pages,refs,plan,w):
    prior=load(W_PLAN);registry={c['id']:c for c in enumerate_configs(prior)}
    frozen=load(W_RESULT)
    needed=sorted({i for f in frozen['front'].values() for i in f['safe_additive']})
    need([c['id'] for c in plan['pool']]==needed,'Pool differs from frozen train Pareto fronts')
    raw={};safe={};families={}
    for s in frozen['shortlist']:
        c=s['config'];validate(c,prior);need(c==registry[c['id']],'Frozen registry drift')
        i=c['id'];families[i]=c['family']
        for p in pages:
            out,work=dispatch(p,c);raw[i,pagekey(p)]=(out,work)
            safe.setdefault(pagekey(p),{})[i]=prepare_candidates(p,out)
    need(all(registry[c['id']]==c for c in plan['pool']),'Pool config drift')
    init_old(pages,refs,set(plan['train']),set(plan['exposed_check']))
    replay=[]
    for s in frozen['shortlist']:
        c=s['config'];i=c['id']
        for split in ('train','exposed_check'):
            current=evaluate_old((c,split),generator=lambda p,c:raw[c['id'],pagekey(p)])
            need(all(current[k]==v for k,v in s[split].items()),'Frozen W replay drift')
        replay.append(i)
    return safe,families,replay

def initialize(pages,refs,plan,safe,families):
    global _STATE
    _STATE=pages,refs,set(plan['train']),set(plan['exposed_check']),safe,families
def evaluate(task,trace=False):
    c,split=task;pages,refs,train,check,safe,families=_STATE;ids=train if split=='train' else check
    sums=Counter();per={};lost=[];recovered=[];evidence=[];start=time.perf_counter()
    for page in pages:
        if page.paper not in ids:continue
        ref=refs[pagekey(page)]
        base=[{'object_id':i,'bbox':b} for i,b in page.baseline]
        chosen=select(page,c,safe[pagekey(page)],families)
        before=match(ref,base)
        after=match(ref,base+[candidate(page,p) for p,_ in chosen])
        b={m['reference_id'] for m in before['matches']};a={m['reference_id'] for m in after['matches']}
        lost.extend(sorted(b-a));recovered.extend(sorted(a-b))
        counts={k:after[k] for k in ('tp','fp','fn')}
        sums.update(counts);per.setdefault(page.paper,Counter()).update(counts)
        if trace:
            for p,votes in chosen:
                verify_candidate(page,p)
                evidence.append({'paper':page.paper,'page':page.page,'line_refs':[page.lines[i].ref for i in p[0]],
                    'glyph_refs':sorted(p[2]),'bbox':p[1],'supporting_config_ids':votes,
                    'supporting_families':[families[i] for i in votes]})
    result={'config':c,'split':split,'metrics':summarize(dict(sums)),'paper_counts':per,'lost':sorted(lost),
        'recovered':sorted(recovered),'seconds':time.perf_counter()-start}
    if trace:result['proposals']=evidence
    return result

def front(rows):
    best={}
    for r in rows:
        if r['lost']:continue
        key=(r['metrics']['tp'],r['metrics']['fp'])
        rank=lambda r:(len(r['config']['members']),r['config']['id'])
        if key not in best or rank(r)<rank(best[key]):best[key]=r
    return [r for (t,f),r in sorted(best.items(),key=lambda kv:(-kv[0][0],kv[0][1]))
        if not any(x>=t and y<=f and (x,y)!=(t,f) for x,y in best)]

def run(root,workers):
    plan=load(PLAN);w=load(W_RESULT);start=time.perf_counter()
    pages,refs,pins,baseline=prepare(root,include_structure=True)
    prep=time.perf_counter()-start;start=time.perf_counter()
    safe,families,replay=prepare_pool(pages,refs,plan,w)
    cache_time=time.perf_counter()-start
    cs=configurations(plan);by_size=dict(Counter(len(c['members']) for c in cs))
    need(len(cs)==plan['expected_trials'] and {str(k):v for k,v in by_size.items()}==plan['expected_by_size'],'Ensemble space drift')
    need(len({(c['members'],c['support'],c['votes'],c['conflict']) for c in cs})==len(cs),'Duplicate trial')
    need(not set(plan['train'])&set(plan['exposed_check']) and set(plan['train'])|set(plan['exposed_check'])=={p.paper for p in pages},'Split drift')
    start=time.perf_counter()
    with ProcessPoolExecutor(max_workers=workers,initializer=initialize,initargs=(pages,refs,plan,safe,families)) as pool:
        rows=list(pool.map(evaluate,[(c,'train') for c in cs],chunksize=32))
        chosen=front(rows);checks=list(pool.map(evaluate,[(r['config'],'exposed_check') for r in chosen]))
    # Singleton ensemble is exactly the frozen individual's safe-additive path.
    old={s['config']['id']:s for s in w['shortlist']}
    for row in rows:
        if len(row['config']['members'])==1:
            expected=old[row['config']['members'][0]]['train']
            need(row['metrics']==expected['safe_additive'] and row['lost']==expected['lost'] and row['recovered']==expected['recovered'],'Singleton drift')
    initialize(pages,refs,plan,safe,families)
    traces=[]
    for r,s in zip(chosen,checks,strict=True):
        for x in (r,s):
            replayed=evaluate((x['config'],x['split']),trace=True)
            need(all(replayed[k]==v for k,v in x.items() if k!='seconds'),'Ensemble trace drift')
            traces.append(replayed)
    return {'revision':plan['revision'],'scope':'DEVELOPMENT_DRAFT_ONLY','plan_sha256':pin(PLAN),'holdout':'NOT_EVALUATED',
        'approval':'NOT_EVALUATED','default_changed':False,'baseline':baseline,'source_pins':pins,'prepared_pages':len(pages),
        'parse_count':len({p.paper for p in pages}),'individual_replayed':replay,'pool':plan['pool'],
        'trial_count':len(rows),'by_size':by_size,'workers':workers,'preparation_seconds':prep,'candidate_cache_seconds':cache_time,
        'search_seconds':time.perf_counter()-start,'trials':rows,'shortlist':[{'train':r,'exposed_check':s} for r,s in zip(chosen,checks,strict=True)],'traces':traces}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--workers',type=int,choices=(1,2,4),default=2);a=p.parse_args()
    r=run(a.pdf_root,a.workers)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,indent=2,sort_keys=True,allow_nan=False)
    summary={k:v for k,v in r.items() if k not in ('trials','source_pins','traces','shortlist','pool')}
    summary['shortlist']=[{split:{k:v for k,v in s[split].items() if k!='seconds'} for split in ('train','exposed_check')} for s in r['shortlist']]
    print(json.dumps(summary,sort_keys=True))
if __name__=='__main__':main()
