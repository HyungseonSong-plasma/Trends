"""Evaluate finite routing and gating rules on exposed source-bound candidates."""
import argparse,json,time
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from verification.algorithm_search.cache import prepare
from verification.ensemble_search.runner import prepare_pool,initialize,evaluate as replay,candidate,pagekey,PLAN as X_PLAN,W_RESULT
from verification.ensemble_search.selection import select,verify_candidate,conflict
from verification.reference_localization import ROOT,load,pin,need,match,summarize
from .rules import configurations,route_features,describe,screen,complexity

PLAN=ROOT/'rev04e05y/evaluation_plan.json'
X_RESULT=ROOT/'rev04e05x/result.json'
def compact_metrics(rows):
    counts={k:sum(r['counts'][k] for r in rows) for k in ('tp','fp','fn')}
    return summarize(counts)

def evaluate(c,pages,refs,prepared,split,trace=False):
    rows=[];signature=[];recovered=[];lost=[];routes=Counter();details=[]
    for p in pages:
        key=pagekey(p);features,proposals=prepared[key];route_id,screened=screen(c,features,proposals)
        kept=[q for q,e,why in screened if not why]
        need(not any(conflict(a,b) for i,a in enumerate(kept) for b in kept[i+1:]),'Conflicting retained candidates')
        signature.append((key,tuple(q[0] for q in kept)))
        routes[route_id]+=1
        ref=refs[key];base=[{'object_id':i,'bbox':b} for i,b in p.baseline]
        before=match(ref,base);after=match(ref,base+[candidate(p,q) for q in kept])
        old={x['reference_id'] for x in before['matches']};new={x['reference_id'] for x in after['matches']}
        recovered.extend(new-old);lost.extend(old-new)
        rows.append({'paper':p.paper,'page':p.page,'counts':{k:after[k] for k in ('tp','fp','fn')}})
        if trace:
            for q,e,why in screened:
                verify_candidate(p,q)
                details.append({'paper':p.paper,'page':p.page,'route_id':route_id,'line_refs':[p.lines[i].ref for i in q[0]],
                    'glyph_refs':sorted(q[2]),'bbox':q[1],'features':asdict(e),'rejected':why})
    result={'config':c,'split':split,'metrics':compact_metrics(rows),'rows':rows,'recovered':sorted(recovered),'lost':sorted(lost),
        'route_counts':dict(routes)}
    if trace:result['candidate_traces']=details
    return result,tuple(signature)

def front(rows):
    best={}
    for r in rows:
        if r['lost']:continue
        v=(r['metrics']['tp'],r['metrics']['fp']);c=r['config']
        rank=(complexity(c),c['route']['test']!='always',c['id'])
        if v not in best or rank<best[v][0]:best[v]=(rank,r)
    return [r for (t,f),(_,r) in sorted(best.items(),key=lambda x:(-x[0][0],x[0][1]))
        if not any(a>=t and b<=f and (a,b)!=(t,f) for a,b in best)]

def run(root):
    plan=load(PLAN);xp=load(X_PLAN);old=load(X_RESULT);start=time.perf_counter()
    pages,refs,pins,baseline=prepare(root,include_structure=True);prep=time.perf_counter()-start;start=time.perf_counter()
    safe,families,replayed=prepare_pool(pages,refs,xp,load(W_RESULT))
    initialize(pages,refs,xp,safe,families)
    controls={}
    for pair in old['shortlist']:
        c=pair['train']['config'];controls[c['id']]=c
        for split in ('train','exposed_check'):
            actual=replay((c,split))
            need(all(actual[k]==v for k,v in pair[split].items()),'X replay drift')
    pool_ids={c['id'] for c in xp['pool']}
    prepared={}
    for p in pages:
        key=pagekey(p);members={i:v for i,v in safe[key].items() if i in pool_ids}
        prepared[key]=(route_features(p),{i:tuple((q,describe(p,q,members,families)) for q,_ in select(p,c,safe[key],families)) for i,c in controls.items()})
    cache=time.perf_counter()-start
    train=[p for p in pages if p.paper in plan['train']];check=[p for p in pages if p.paper in plan['exposed_check']]
    need(len(train)+len(check)==len(pages) and not set(plan['train'])&set(plan['exposed_check']),'Split drift')
    cs=configurations(plan);need(len(cs)==plan['expected_trials'],'Trial count drift')
    start=time.perf_counter();rows=[];behaviors=set()
    for c in cs:
        row,sig=evaluate(c,train,refs,prepared,'train')
        rows.append(row);behaviors.add(sig)
    fixed=[]
    for c in cs:
        if c['route']['test']=='always' and complexity(c)==0:
            i=c['route']['yes'];pair=next(s for s in old['shortlist'] if s['train']['config']['id']==i)
            for split,ps in (('train',train),('exposed_check',check)):
                row,_=evaluate(c,ps,refs,prepared,split)
                need(all(row[k]==pair[split][k] for k in ('metrics','lost','recovered')),'Unfiltered control drift')
            fixed.append(i)
    shortlist=[]
    for row in front(rows):
        c=row['config'];a,_=evaluate(c,train,refs,prepared,'train',trace=True)
        b,_=evaluate(c,check,refs,prepared,'exposed_check',trace=True)
        need(all(a[k]==v for k,v in row.items()),'Trace drift')
        shortlist.append({'train':a,'exposed_check':b})
    return {'revision':plan['revision'],'scope':'DEVELOPMENT_DRAFT_ONLY','approval':'NOT_EVALUATED','holdout':'NOT_EVALUATED',
        'machine_learning':'DEFERRED','default_changed':False,'plan_sha256':pin(PLAN),'baseline':baseline,
        'source_pins':pins,'prepared_pages':len(pages),'parse_count':len({p.paper for p in pages}),
        'individual_replayed':replayed,'ensemble_replayed':sorted(controls),'fixed_replayed':sorted(fixed),
        'trial_count':len(rows),'train_unique_behaviors':len(behaviors),'preparation_seconds':prep,'cache_seconds':cache,
        'search_seconds':time.perf_counter()-start,'trials':rows,'shortlist':shortlist,
        'pool_candidate_counts':{str(i):sum(len(x[1][i]) for x in prepared.values()) for i in controls}}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    summary={k:v for k,v in r.items() if k not in ('trials','source_pins','shortlist')}
    summary['shortlist']=[{split:{k:v for k,v in s[split].items() if k not in ('rows','candidate_traces')} for split in ('train','exposed_check')} for s in r['shortlist']]
    print(json.dumps(summary,sort_keys=True))
if __name__=='__main__':main()
