"""Search all finite screening rules on line-only candidate hypotheses."""
import argparse,json,time
from collections import Counter
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,match
from verification.reference_review import normalize
from verification.detector_research.runner import prepare_anchors
from verification.ensemble_search.runner import pagekey
from .screen import configurations,generate,masks,kept_mask,edges,matching,complexity

FOLDER=ROOT/'rev04e05z_d4'
PLAN=FOLDER/'evaluation_plan.json'
D3=ROOT/'rev04e05z_d3/result.json'

def evaluate(c,records,trace=False):
    total=Counter();papers={};lost=[];evidence=[]
    for p,refs,pool,keys,ms,es,boxes in records:
        mask=kept_mask(ms,c,len(keys));covered,owners=matching(es,mask)
        row={'references':len(refs),'covered':covered,'matched':len(owners),'candidates':mask.bit_count()}
        total.update(row);papers.setdefault(p.paper,Counter()).update(row)
        assigned=set(owners.values())
        lost.extend(r['object_id'] for i,r in enumerate(refs) if i not in assigned)
        if trace:
            retained=[i for i in range(len(keys)) if mask>>i&1]
            candidates=[{'object_id':str(i),'bbox':boxes[i]} for i in retained]
            m=match(refs,candidates);need(m['tp']==len(owners),'Cached matcher drift')
            need({x['reference_id'] for x in m['matches']}=={refs[i]['object_id'] for i in assigned},'Cached matcher identity drift')
            evidence.append({'paper':p.paper,'page':p.page,'counts':row,'matches':m['matches'],
                'retained':[{'object_id':str(i),**pool.evidence(keys[i])} for i in retained]})
    out={'config':c,**dict(total),'unmatched':sorted(lost),'paper_counts':papers}
    if trace:out['trace']=evidence
    return out

def front(rows):
    best={}
    for r in rows:
        v=r['matched'],r['candidates']
        rank=complexity(r['config']),r['config']['id']
        if v not in best or rank<best[v][0]:best[v]=(rank,r)
    return [r for (t,f),(_,r) in sorted(best.items(),key=lambda x:(-x[0][0],x[0][1]))
        if not any(x>=t and y<=f and (x,y)!=(t,f) for x,y in best)]

def run(root):
    plan=load(PLAN);d3=load(D3);start=time.perf_counter()
    pages,refs,pins,anchors,controls,replayed=prepare_anchors(root)
    records=[]
    for p in pages:
        rs=refs[pagekey(p)];pool,keys,fs=generate(p)
        boxes=[normalize(k[1],p.width,p.height) for k in keys]
        es=edges(rs,boxes)
        records.append((p,rs,pool,keys,masks(fs,plan['space']),es,boxes))
    cs=configurations(plan);need(len(cs)==plan['expected_trials'],'Rule space drift')
    neutral=next(c for c in cs if complexity(c)==0)
    base=evaluate(neutral,records)
    expected=d3['stages']['line']['alone']
    need(all(base[k]==expected[k] for k in ('references','covered','matched','candidates','unmatched')),'D3 line-only replay drift')
    # independently replay exact frozen matcher on the unfiltered inventory per page
    for p,rs,pool,keys,ms,es,boxes in records:
        covered,owners=matching(es,(1<<len(keys))-1)
        frozen=match(rs,[{'object_id':str(i),'bbox':b} for i,b in enumerate(boxes)])
        need(frozen['tp']==len(owners) and {x['reference_id'] for x in frozen['matches']}=={rs[i]['object_id'] for i in owners.values()},'Unfiltered matcher drift')
    prep=time.perf_counter()-start;start=time.perf_counter()
    rows=[evaluate(c,records) for c in cs]
    full=[r for r in rows if r['matched']==r['references']==69]
    need(full,'No full-recall rule')
    selected=min(full,key=lambda r:(r['candidates'],complexity(r['config']),r['config']['id']))
    trace=evaluate(selected['config'],records,trace=True)
    need(all(trace[k]==v for k,v in selected.items()),'Selected trace drift')
    return {'revision':plan['revision'],'scope':'DEVELOPMENT_DRAFT_ONLY','holdout':'NOT_EVALUATED',
        'machine_learning':'DEFERRED','classification':'NOT_EVALUATED','default_changed':False,'plan_sha256':pin(PLAN),
        'annotation_sha256':d3['annotation_sha256'],'source_pins':pins,'pages':len(pages),'references':69,
        'individual_replayed':replayed,'trial_count':len(rows),'full_recall_settings':len(full),'baseline':base,
        'selected':selected,'reduction':1-selected['candidates']/base['candidates'],'front':front(rows),
        'trials':rows,'trace':trace['trace'],'preparation_seconds':prep,'search_seconds':time.perf_counter()-start}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,separators=(',',':'),allow_nan=False)
    summary={k:v for k,v in r.items() if k not in ('trials','trace','source_pins','front')}
    summary['front']=[{k:v for k,v in x.items() if k!='paper_counts'} for x in r['front']]
    print(json.dumps(summary,sort_keys=True))
if __name__=='__main__':main()
