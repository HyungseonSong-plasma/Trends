"""Re-evaluate fixed X/Y rules and optimize on all ten exposed development PDFs."""
import argparse,json,time
from pathlib import Path
from collections import Counter
from verification.reference_localization import ROOT,load,pin,need,match,summarize
from verification.algorithm_search.cache import prepare
from verification.algorithm_search.registry import dispatch
from verification.ensemble_search.runner import prepare_pool,initialize,evaluate as replay,pagekey,PLAN as X_PLAN,W_RESULT
from verification.ensemble_search.selection import select,prepare_candidates
from verification.adaptive_search.rules import configurations,route_features,describe,complexity
from verification.adaptive_search.runner import evaluate,front,PLAN as Y_PLAN,X_RESULT
from .cache import prepare_new

FOLDER=ROOT/'rev04e05z_d1'
def split_metrics(row,ids):
    counts={k:sum(x['counts'][k] for x in row['rows'] if x['paper'] in ids) for k in ('tp','fp','fn')}
    return summarize(counts)
def compact(row):
    return {k:v for k,v in row.items() if k not in ('rows','candidate_traces')}

def run(root):
    start=time.perf_counter()
    old,old_refs,old_pins,old_base=prepare(root,include_structure=True)
    new,new_refs,new_pins,new_base=prepare_new(root)
    pages=old+new;refs={**old_refs,**new_refs};old_ids={p.paper for p in old};new_ids={p.paper for p in new}
    need(len(old_ids)==7 and len(new_ids)==3 and not old_ids&new_ids,'Corpus overlap')
    xp=load(X_PLAN);yp=load(Y_PLAN);x=load(X_RESULT);y=load(ROOT/'rev04e05y/result.json')
    safe,families,replayed=prepare_pool(old,old_refs,xp,load(W_RESULT))
    initialize(old,old_refs,xp,safe,families)
    controls={}
    for pair in x['shortlist']:
        c=pair['train']['config'];controls[c['id']]=c
        for split in ('train','exposed_check'):
            need(all(replay((c,split))[k]==v for k,v in pair[split].items()),'X replay drift')
    for p in new:
        safe[pagekey(p)]={}
        for c in xp['pool']:
            out,_=dispatch(p,c)
            safe[pagekey(p)][c['id']]=prepare_candidates(p,out)
    pool_ids={c['id'] for c in xp['pool']};prepared={}
    for p in pages:
        key=pagekey(p);members={i:v for i,v in safe[key].items() if i in pool_ids}
        prepared[key]=(route_features(p),{i:tuple((q,describe(p,q,members,families)) for q,_ in select(p,c,safe[key],families)) for i,c in controls.items()})
    cs=configurations(yp);need(len(cs)==972,'Y configuration drift')
    by_id={c['id']:c for c in cs};fixed_ids=[c['id'] for c in cs if c['route']['test']=='always' and complexity(c)==0]
    old_y_ids=[]
    for pair in y['shortlist']:
        c=pair['train']['config'];need(by_id[c['id']]==c,'Y config drift');old_y_ids.append(c['id'])
        for split,ids in (('train',yp['train']),('exposed_check',yp['exposed_check'])):
            row,_=evaluate(c,[p for p in old if p.paper in ids],old_refs,prepared,split)
            need(all(json.loads(json.dumps(row[k]))==v for k,v in pair[split].items()),'Y replay drift')
    need(len(fixed_ids)==3 and len(old_y_ids)==2,'Control count drift')
    # No prior recovered reference may disappear compared with the old precision-priority rule.
    guard=next(s for s in y['shortlist'] if s['train']['config']['id']==263)
    protected_refs=set(guard['train']['recovered']+guard['exposed_check']['recovered'])
    prep=time.perf_counter()-start;start=time.perf_counter()
    rows=[];behaviors=set()
    for c in cs:
        row,sig=evaluate(c,pages,refs,prepared,'development')
        row['old']=split_metrics(row,old_ids);row['new']=split_metrics(row,new_ids)
        row['lost_prior_y263']=sorted(protected_refs-set(row['recovered']))
        rows.append(row);behaviors.add(sig)
    eligible=[r for r in rows if not r['lost_prior_y263']]
    chosen=front(eligible)
    controls_out=[compact(rows[i]) for i in fixed_ids+old_y_ids]
    traces=[]
    for row in chosen:
        a,_=evaluate(row['config'],pages,refs,prepared,'development',trace=True)
        need(all(a[k]==v for k,v in row.items() if k not in ('old','new','lost_prior_y263')),'Trace drift')
        traces.append(a)
    return {'revision':'REV-04E-05Z-D1','scope':'DEVELOPMENT_DRAFT_ONLY','holdout':'NOT_EVALUATED','machine_learning':'DEFERRED',
        'default_changed':False,'plan_sha256':pin(FOLDER/'evaluation_plan.json'),'annotation_sha256':pin(FOLDER/'reference_draft.json'),
        'manifest_sha256':pin(FOLDER/'manifest.json'),'old_baseline':summarize(old_base),'new_baseline':summarize(new_base),
        'old_pages':len(old),'new_pages':len(new),'old_references':33,'new_references':36,'source_pins':old_pins+new_pins,
        'individual_replayed':replayed,'x_replayed':sorted(controls),'y_replayed':old_y_ids,'trial_count':len(rows),
        'eligible_count':len(eligible),'unique_behaviors':len(behaviors),'preparation_seconds':prep,'search_seconds':time.perf_counter()-start,
        'controls':controls_out,'shortlist':[compact(r) for r in chosen],'trials':rows,'traces':traces}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ('source_pins','trials','traces')},sort_keys=True))
if __name__=='__main__':main()
