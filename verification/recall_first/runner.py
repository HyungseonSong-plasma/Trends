"""Measure candidate coverage independently of classification on frozen development drafts."""
import argparse,json,time
from collections import Counter
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from verification.reference_localization import ROOT,load,pin,need,match,iou
from verification.reference_review import normalize
from verification.detector_research.runner import prepare_anchors,retain,counts,matched
from verification.ensemble_search.runner import pagekey,candidate,W_PLAN
from verification.ensemble_search.selection import prepare_candidates
from verification.algorithm_search.registry import enumerate_configs,dispatch
from .generation import Pool

FOLDER=ROOT/'rev04e05z_d3'
PLAN=FOLDER/'evaluation_plan.json'
STAGES=('raw','line','band','glyph')
def coverage(refs,candidates):
    edges={r['object_id']:max((iou(r['bbox'],q['bbox']) for q in candidates),default=0.0) for r in refs}
    m=match(refs,candidates)
    return {'covered':sum(v>=.5 for v in edges.values()),'matched':m['tp'],'max_iou':edges,
        'unmatched':m['unmatched_references'],'candidates':len(candidates)}

def page_task(task):
    p,refs,anchor,cs,d2=task
    pool=Pool(p)
    base=[{'object_id':i,'bbox':b} for i,b in p.baseline]+[candidate(p,q) for q in anchor]
    raw,work=dispatch(p,d2)
    base+= [candidate(p,q) for q in retain(p,prepare_candidates(p,raw),anchor,'native_label')]
    control=match(refs,base)
    for c in cs:
        raw,_=dispatch(p,c)
        for q in raw:pool.add_raw(q,c)
    pool.expand()
    keys=sorted(pool.items)
    candidates=[{'object_id':f'candidate-{i}','bbox':normalize(k[1],p.width,p.height)} for i,k in enumerate(keys)]
    rows={};active=set()
    for stage in STAGES:
        stage_ids={i for i,k in enumerate(keys) if stage in pool.items[k]['stages']}
        active.update(stage_ids)
        rows[stage]={'alone':coverage(refs,[candidates[i] for i in sorted(stage_ids)]),
            'cumulative':coverage(refs,[candidates[i] for i in sorted(active)])}
    combined=coverage(refs,base+candidates)
    # Full hypothesis inventory is persisted; only geometric source identity, no raw article text.
    evidence=[{'object_id':q['object_id'],**pool.evidence(k)} for q,k in zip(candidates,keys,strict=True)]
    best=[]
    for ref in refs:
        ranked=sorted(((iou(ref['bbox'],q['bbox']),i) for i,q in enumerate(candidates)),key=lambda x:(-x[0],x[1]))
        if ranked:best.append({'reference_id':ref['object_id'],'iou':ranked[0][0],'candidate_id':candidates[ranked[0][1]]['object_id']})
    return {'paper':p.paper,'page':p.page,'references':len(refs),'control':counts(control),
        'control_matched':sorted(matched(control)),'stages':rows,'combined':combined,
        'unique_candidates':len(keys),'best':best,'hypotheses':evidence}

def aggregate(rows,stage=None,kind=None):
    rs=[r['combined'] if stage is None else r['stages'][stage][kind] for r in rows]
    n=sum(r['references'] for r in rows)
    return {'references':n,'covered':sum(r['covered'] for r in rs),'matched':sum(r['matched'] for r in rs),
        'candidates':sum(r['candidates'] for r in rs),'unmatched':sorted(i for r in rs for i in r['unmatched'])}

def run(root,workers):
    plan=load(PLAN);start=time.perf_counter()
    pages,refs,pins,anchors,controls,replayed=prepare_anchors(root)
    d2result=load(ROOT/'rev04e05z_d2/result.json')
    d2=next(r['detector'] for r in d2result['shortlist'] if r['anchor']==560 and r['detector']['id']==1443)
    cs=enumerate_configs(load(W_PLAN));need(len(cs)==5004,'Registry drift')
    prep=time.perf_counter()-start;start=time.perf_counter()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows=list(pool.map(page_task,[(p,refs[pagekey(p)],anchors[560][pagekey(p)],cs,d2) for p in pages],chunksize=1))
    control={k:sum(r['control'][k] for r in rows) for k in ('tp','fp','fn')}
    need(control=={'tp':44,'fp':16,'fn':25},'D2 control drift')
    need(len(rows)==33 and sum(r['references'] for r in rows)==69,'Scope drift')
    summary={s:{k:aggregate(rows,s,k) for k in ('alone','cumulative')} for s in STAGES}
    return {'revision':plan['revision'],'scope':'DEVELOPMENT_DRAFT_ONLY','holdout':'NOT_EVALUATED','machine_learning':'DEFERRED','default_changed':False,
        'plan_sha256':pin(PLAN),'annotation_sha256':d2result['annotation_sha256'],'pages':len(rows),'references':69,
        'detector_count':len(cs),'individual_replayed':replayed,'control':control,'stages':summary,'combined':aggregate(rows),
        'candidate_count':sum(r['unique_candidates'] for r in rows),'max_page_candidates':max(r['unique_candidates'] for r in rows),
        'per_page':[{k:v for k,v in r.items() if k!='hypotheses'} for r in rows],
        'source_pins':pins,'preparation_seconds':prep,'search_seconds':time.perf_counter()-start,
        'classification':'NOT_EVALUATED','hypotheses':[{k:r[k] for k in ('paper','page','hypotheses')} for r in rows]}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--workers',type=int,choices=(1,2,4),default=2);a=p.parse_args()
    r=run(a.pdf_root,a.workers)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,separators=(',',':'),allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ('hypotheses','source_pins','per_page')},sort_keys=True))
if __name__=='__main__':main()
