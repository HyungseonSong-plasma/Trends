"""Evaluate frozen D3 and D4 once, without parameter search, on G1 draft refs."""
import argparse,json,time
from collections import Counter
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,match,iou
from verification.reference_review import normalize
from verification.ensemble_search.runner import pagekey
from verification.recall_screening.screen import generate,passes
from .cache import prepare_generalization

FOLDER=ROOT/'rev04e05z_g1'
PLAN=FOLDER/'evaluation_plan.json'
D4=ROOT/'rev04e05z_d4/result.json'
D3=ROOT/'rev04e05z_d3/result.json'

def keep(f,c):
    return all(passes(f,k,v) for k,v in c.items() if k!='id')

def assess(refs,candidates):
    # Independent coverage is distinct from one-to-one maximum-cardinality matching.
    m=match(refs,candidates)
    best={r['object_id']:max((iou(r['bbox'],q['bbox']) for q in candidates),default=0.) for r in refs}
    return {'references':len(refs),'candidates':len(candidates),
        'covered':sum(v>=.5 for v in best.values()),'matched':m['tp'],
        'unmatched':m['unmatched_references'],'matches':m['matches'],'max_iou':best}

def run(root):
    plan=load(PLAN);d3=load(D3);d4=load(D4)
    config=plan['controls']['D4'];need(config==d4['selected']['config'],'Frozen D4 config drift')
    need(d3['stages']['line']['alone']['candidates']==67546 and d3['stages']['line']['alone']['matched']==69,'D3 evidence drift')
    need(d4['selected']['candidates']==6068 and d4['selected']['matched']==69,'D4 evidence drift')
    start=time.perf_counter();pages,refs,pins,_=prepare_generalization(root)
    prep=time.perf_counter()-start;generate_seconds=screen_seconds=evaluation_seconds=0.
    totals={k:Counter() for k in ('D3','D4')};papers={};rows=[];unmatched={k:[] for k in totals}
    label_counts={k:Counter() for k in totals}
    for p in pages:
        k=pagekey(p);rs=refs[k];start=time.perf_counter()
        pool,keys,fs=generate(p)
        boxes=[normalize(key[1],p.width,p.height) for key in keys]
        candidates=[{'object_id':str(i),'bbox':b} for i,b in enumerate(boxes)]
        generate_seconds+=time.perf_counter()-start;start=time.perf_counter()
        retained=[q for q,f in zip(candidates,fs,strict=True) if keep(f,config)]
        screen_seconds+=time.perf_counter()-start;start=time.perf_counter()
        row={'paper':p.paper,'page':p.page}
        for stage,qs in (('D3',candidates),('D4',retained)):
            result=assess(rs,qs);row[stage]=result
            result['matched_source']=[{'reference_id':m['reference_id'],'candidate_id':m['candidate_id'],
                **pool.evidence(keys[int(m['candidate_id'])])} for m in result['matches']]
            stats={a:result[a] for a in ('references','candidates','covered','matched')}
            totals[stage].update(stats);papers.setdefault(p.paper,{k:Counter() for k in totals})[stage].update(stats)
            unmatched[stage].extend(result['unmatched'])
            missed=set(result['unmatched'])
            for ref in rs:
                category='numbered' if ref['label'] is not None else 'unnumbered'
                label_counts[stage][category+'_references']+=1
                label_counts[stage][category+'_matched']+=ref['object_id'] not in missed
        need(row['D4']['matched']<=row['D3']['matched'] and row['D4']['covered']<=row['D3']['covered'],'Subset matching drift')
        rows.append(row);evaluation_seconds+=time.perf_counter()-start
    need(len(rows)==69 and totals['D3']['references']==172,'Scope drift')
    def metrics(t):
        return {**t,'candidate_recall':t['matched']/t['references'] if t['references'] else None,
                'independent_coverage':t['covered']/t['references'] if t['references'] else None}
    summary={k:metrics(v) for k,v in totals.items()}
    return {'revision':plan['revision'],'scope':'DRAFT_OUT_OF_DEVELOPMENT','review_status':'NOT_EVALUATED',
        'classification':'NOT_EVALUATED','final_holdout':'NOT_EVALUATED','machine_learning':'DEFERRED',
        'default_changed':False,'rule_tuning':False,'plan_sha256':pin(PLAN),'manifest_sha256':pin(FOLDER/'manifest.json'),
        'annotation_sha256':pin(FOLDER/'reference_draft.json'),'config':config,'pages':len(rows),'references':172,
        'development':plan['controls']['development'],'results':summary,
        'paper_counts':{p:{k:metrics(v) for k,v in a.items()} for p,a in papers.items()},
        'label_counts':label_counts,'unmatched':{k:sorted(v) for k,v in unmatched.items()},
        'candidate_reduction':1-totals['D4']['candidates']/totals['D3']['candidates'],
        'zero_reference_pages':sum(not r['D3']['references'] for r in rows),
        'source_pins':pins,'rows':rows,'preparation_seconds':prep,'generation_seconds':generate_seconds,
        'screening_seconds':screen_seconds,'evaluation_seconds':evaluation_seconds}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,separators=(',',':'),allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ('rows','source_pins')},sort_keys=True))
if __name__=='__main__':main()
