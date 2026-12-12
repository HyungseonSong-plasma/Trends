"""Re-search detectors as source-safe additions to frozen Y anchors."""
import argparse,json,time
from pathlib import Path
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from verification.reference_localization import ROOT,load,pin,need,match,summarize,iou
from verification.algorithm_search.cache import prepare
from verification.development_extension.cache import prepare_new
from verification.algorithm_search.registry import dispatch,enumerate_configs,validate,signature
from verification.ensemble_search.runner import prepare_pool,initialize as init_x,evaluate as replay_x,pagekey,candidate,PLAN as X_PLAN,W_RESULT,W_PLAN
from verification.ensemble_search.selection import select,prepare_candidates,verify_candidate,conflict,labels
from verification.adaptive_search.rules import route_features,describe,screen
from verification.adaptive_search.runner import evaluate as replay_y,X_RESULT
from verification.reference_review import normalize

FOLDER=ROOT/'rev04e05z_d2'
PLAN=FOLDER/'evaluation_plan.json'
D1=ROOT/'rev04e05z_d1/result.json'
Y=ROOT/'rev04e05y/result.json'
_STATE=None

def matched(result):return {x['reference_id'] for x in result['matches']}
def counts(r):return {k:r[k] for k in ('tp','fp','fn')}
def compact(row):return {k:v for k,v in row.items() if k not in ('rows','candidate_traces')}

def prepare_anchors(root):
    old,or_,op,ob=prepare(root,include_structure=True)
    new,nr,np,nb=prepare_new(root)
    pages=old+new;refs={**or_,**nr}
    d1=load(D1);xp=load(X_PLAN);x=load(X_RESULT);y=load(Y)
    need(summarize(ob)==d1['old_baseline'] and summarize(nb)==d1['new_baseline'],'D1 baseline drift')
    need(len(pages)==33 and len({p.paper for p in pages})==10 and sum(map(len,refs.values()))==69,'Scope drift')
    safe,families,replayed=prepare_pool(old,or_,xp,load(W_RESULT))
    init_x(old,or_,xp,safe,families)
    controls={}
    for pair in x['shortlist']:
        c=pair['train']['config'];controls[c['id']]=c
        for split in ('train','exposed_check'):
            row=replay_x((c,split))
            need(all(row[k]==v for k,v in pair[split].items()),'X replay drift')
    for p in new:
        safe[pagekey(p)]={c['id']:prepare_candidates(p,dispatch(p,c)[0]) for c in xp['pool']}
    pool={c['id'] for c in xp['pool']};prepared={}
    for p in pages:
        k=pagekey(p);members={i:v for i,v in safe[k].items() if i in pool}
        prepared[k]=(route_features(p),{i:tuple((q,describe(p,q,members,families)) for q,_ in select(p,c,safe[k],families)) for i,c in controls.items()})
    anchors={};anchor_results={}
    for pair in y['shortlist']:
        c=pair['train']['config'];i=c['id']
        for split,expected in pair.items():
            ids={q.paper for q in old if q.paper in (xp['train'] if split=='train' else xp['exposed_check'])}
            row,_=replay_y(c,[q for q in old if q.paper in ids],or_,prepared,split)
            need(all(json.loads(json.dumps(row[k]))==v for k,v in expected.items()),'Y replay drift')
        row,_=replay_y(c,pages,refs,prepared,'development')
        expected=next(q for q in d1['shortlist'] if q['config']['id']==i)
        need(all(json.loads(json.dumps(row[k]))==v for k,v in expected.items() if k in row),'D1 anchor drift')
        anchor_results[i]=expected
        anchors[i]={}
        for p in pages:
            k=pagekey(p);fs,ps=prepared[k];_,screened=screen(c,fs,ps)
            qs=tuple(q for q,e,why in screened if not why)
            anchors[i][k]=qs
    return pages,refs,op+np,anchors,anchor_results,replayed

def retain(page,proposals,anchor,gate):
    return tuple(p for p in proposals if not any(conflict(p,q) for q in anchor)
        and (gate=='all' or bool(labels(page,p))))

def initialize(pages,refs,anchors):
    global _STATE
    records=[]
    for page in pages:
        k=pagekey(page);ref=refs[k];base=[{'object_id':i,'bbox':b} for i,b in page.baseline]
        ar={}
        for a,m in anchors.items():
            qs=m[k];bs=base+[candidate(page,q) for q in qs];before=match(ref,bs)
            ar[a]=(qs,bs,matched(before))
        misses=[o for o in ref if o['object_id'] not in ar[560][2]]
        # Reference identity follows the frozen annotation schema.
        diagnostic={o['object_id']:max((iou(o['bbox'],q['bbox']) for q in ar[560][1]),default=0.0) for o in misses}
        records.append((page,ref,ar,misses,diagnostic))
    _STATE=records

def evaluate(c,trace=False):
    records=_STATE
    totals={(a,g):{'old':Counter(),'new':Counter(),'lost':set(),'recovered':set(),'proposals':[]} for a in (263,560) for g in ('all','native_label')}
    diag={};work=0;start=time.perf_counter()
    for page,refs,ar,misses,baseline_iou in records:
        raw,w=dispatch(page,c);work+=w
        safe=prepare_candidates(page,raw)
        for a,(anchor,base,old) in ar.items():
            for gate in ('all','native_label'):
                qs=retain(page,safe,anchor,gate);v=totals[a,gate]
                res=match(refs,base+[candidate(page,q) for q in qs]);now=matched(res)
                v['old' if int(page.paper[1:])<10 else 'new'].update(counts(res))
                v['lost'].update(old-now);v['recovered'].update(now-old)
                if trace:
                    for q in qs:
                        verify_candidate(page,q)
                        v['proposals'].append({'paper':page.paper,'page':page.page,'line_refs':[page.lines[i].ref for i in q[0]],'glyph_refs':sorted(q[2]),'bbox':q[1]})
        for ref in misses:
            ident=ref['object_id'];b=ref['bbox']
            def best(ps):return max((iou(b,normalize(q[1],page.width,page.height)) for q in ps),default=0.0)
            diag[ident]={'anchor':baseline_iou[ident],'raw':best(raw),'safe':best(safe),'anchor_safe':best(retain(page,safe,ar[560][0],'all'))}
    rows=[]
    for (a,g),v in totals.items():
        m={k:summarize(dict(v[k])) for k in ('old','new')}
        row={'detector':c,'anchor':a,'gate':g,**m,'metrics':summarize(dict(v['old']+v['new'])),'lost':sorted(v['lost']),'recovered':sorted(v['recovered']),'work':work}
        if trace:row['proposals']=v['proposals']
        rows.append(row)
    return rows,diag,time.perf_counter()-start

def front(rows):
    best={}
    for r in rows:
        if r['lost']:continue
        v=r['metrics']['tp'],r['metrics']['fp']
        rank=(r['detector']['id'],r['gate']!='all',r['anchor'])
        if v not in best or rank<best[v][0]:best[v]=(rank,r)
    return [r for (t,f),(_,r) in sorted(best.items(),key=lambda x:(-x[0][0],x[0][1]))
        if not any(x>=t and y<=f and (x,y)!=(t,f) for x,y in best)]

def dominates(r,anchor):
    a=r['metrics'];b=anchor['metrics']
    return not r['lost'] and a['tp']>=b['tp'] and a['fp']<=b['fp'] and (a['tp'],a['fp'])!=(b['tp'],b['fp'])

def merge_diagnostics(target,source):
    for ident,stages in source.items():
        row=target.setdefault(ident,{k:0.0 for k in stages})
        for k,v in stages.items():row[k]=max(row[k],v)

def run(root,workers):
    plan=load(PLAN);wp=load(W_PLAN);start=time.perf_counter()
    pages,refs,pins,anchors,controls,replayed=prepare_anchors(root)
    cs=enumerate_configs(wp)
    need(len(cs)==plan['expected_detectors'] and len({signature(c) for c in cs})==len(cs),'Registry drift')
    for c in cs:validate(c,wp)
    prep=time.perf_counter()-start;start=time.perf_counter();rows=[];diagnostics={};cpu=0.0
    with ProcessPoolExecutor(max_workers=workers,initializer=initialize,initargs=(pages,refs,anchors)) as pool:
        for rs,d,t in pool.map(evaluate,cs,chunksize=16):
            rows.extend(rs);merge_diagnostics(diagnostics,d);cpu+=t
    need(len(rows)==plan['expected_trials'],'Trial drift')
    need(len(diagnostics)==26,'Y560 misses drift')
    fronts={str(a):front([r for r in rows if r['anchor']==a]) for a in plan['anchors']}
    selected=front(rows);initialize(pages,refs,anchors);traces=[]
    for row in selected:
        rs,_,_=evaluate(row['detector'],trace=True)
        actual=next(r for r in rs if r['anchor']==row['anchor'] and r['gate']==row['gate'])
        need(all(actual[k]==v for k,v in row.items()),'Trace drift')
        traces.append(actual)
    return {'revision':plan['revision'],'scope':'DEVELOPMENT_DRAFT_ONLY','holdout':'NOT_EVALUATED','machine_learning':'DEFERRED','default_changed':False,
        'plan_sha256':pin(PLAN),'annotation_sha256':load(D1)['annotation_sha256'],'source_pins':pins,'pages':len(pages),'references':69,
        'individual_replayed':replayed,'controls':controls,'detectors':len(cs),'trial_count':len(rows),'eligible_count':sum(not r['lost'] for r in rows),
        'preparation_seconds':prep,'search_seconds':time.perf_counter()-start,'worker_seconds':cpu,'workers':workers,
        'fronts':fronts,'shortlist':selected,'strict_improvements':{str(a):sum(dominates(r,controls[a]) for r in rows if r['anchor']==a) for a in plan['anchors']},
        'diagnostics':diagnostics,'diagnostic_hits':{k:sum(v[k]>=.5 for v in diagnostics.values()) for k in ('anchor','raw','safe','anchor_safe')},
        'trials':rows,'traces':traces}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--workers',type=int,choices=(1,2,4),default=2);a=p.parse_args()
    r=run(a.pdf_root,a.workers)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,indent=2,sort_keys=True,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ('trials','traces','source_pins','diagnostics')},sort_keys=True))
if __name__=='__main__':main()
