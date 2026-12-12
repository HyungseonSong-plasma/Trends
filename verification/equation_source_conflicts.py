"""S3 read-only ownership diagnostic and conservative counterfactual. No product queue changes."""
import argparse,json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from document.equation_components import _glyph_map
from document.equation_containment import QueueKey,_object,_conflict
from document.table_equation_context import _identity,_overlap
from document.equation_unicode_labels import _PATTERN
from document.evidence import canonical,digest
from verification.reference_localization import ROOT,load,pin,need,match,summarize
from verification.reference_review import inputs,normalize
from verification.equation_multiline_components_probe import evaluate as replay

PLAN=ROOT/'rev04e05s3'/'evaluation_plan.json'
S2=ROOT/'rev04e05s2'/'result.json'
Q=ROOT/'rev04e05q'/'result.json'

from document.equation_review_queue import membership,preference,inspect

def serializable_trace(row):
    return {**row,'targets':[asdict(k) for k in row['targets']],
        'owners':[{**o,'key':asdict(o['key'])} for o in row['owners']]}

def evaluate(root,*,observe_queue=None):
    qf=load(Q)['diagnostic'];s2=load(S2);_,pages=inputs()
    frozen={(r['paper'],r['page']):r['after'] for r in qf['rows']}
    traces=[];rows=[]
    def observe(ident,raw,report):
        before=digest(canonical(asdict(report)))
        q=report.baseline.baseline;decisions=inspect(report)
        need(decisions==inspect(report),'Ownership nondeterminism')
        for d in decisions:
            traces.append({'paper':ident,'candidate_id':f"{ident}-component-{d['index']}",**serializable_trace(d)})
        replacements={d['targets'][0]:d['index'] for d in decisions if d['status']=='PREFERRED_REVIEW'}
        need(len(replacements)==sum(d['status']=='PREFERRED_REVIEW' for d in decisions),'Competing target')
        by_page={p.number:p for p in raw}
        def candidate(k,o,w,h):
            cid=(f'{ident}-equation-{k.index}' if k.kind=='legacy' else f'{ident}-{k.kind}-{k.index}')
            return {'object_id':cid,'bbox':normalize(o.bbox,w,h),'label':o.label}
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];p=by_page[n];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            refs=[o for o in page['objects'] if o['kind']=='equation'];base=[];trial=[]
            for k in sorted(q.preferred,key=lambda k:({'legacy':0,'prototype':1,'label-seed':2}[k.kind],k.index)):
                o=_object(q.baseline,k)
                if o.page!=n:continue
                old=candidate(k,o,w,h);base.append(old)
                if k not in replacements:trial.append(old)
                else:
                    i=replacements[k];new=report.decisions[i].proposal
                    trial.append(candidate(QueueKey('component',i),new,w,h))
            b=match(refs,base);need(json.loads(canonical(b))==frozen[ident,n],'Q match drift')
            a=match(refs,trial)
            misses=[]
            for ref in refs:
                if ref['object_id'] not in b['unmatched_references']:continue
                alternatives=[{'candidate_id':f'{ident}-component-{i}','disposition':d.disposition,
                    'ownership_status':next((x['status'] for x in decisions if x['index']==i),None)}
                    for i,d in enumerate(report.decisions) if d.page==n and d.label==ref['label']]
                misses.append({'reference_id':ref['object_id'],'label':ref['label'],
                    'state':'UNNUMBERED_OUT_OF_SCOPE' if ref['label'] is None else 'S2_LABEL_DECISIONS',
                    'alternatives':alternatives})
            rows.append({'paper':ident,'page':n,'before':b,'counterfactual':a,'misses':misses})
        if observe_queue is not None:observe_queue(ident,raw,report)
        need(before==digest(canonical(asdict(report))),'Report mutated')
    prior=replay(root,observe=observe)
    need(prior['dispositions']==s2['decisions'] and
        {k:{v:prior['metrics'][k][v] for v in ('tp','fp','fn')} for k in ('before','after')}==s2['metrics'],'S2 replay drift')
    pinrow=s2['conflicting_missed_alternative']
    hit=[a for row in prior['rows'] for miss in row['missed_alternatives'] if miss['reference_id']==pinrow['reference_id']
        for a in miss['alternatives'] if a['candidate_id']==pinrow['candidate_id']]
    need(len(hit)==1 and hit[0]['iou']==pinrow['iou'] and hit[0]['disposition']==pinrow['disposition'],'S2 candidate drift')
    need(len(rows)==21 and sum(len(r['misses']) for r in rows)==15,'Reference scope drift')
    metrics={k:summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}) for k in ('before','counterfactual')}
    old={m['reference_id'] for r in rows for m in r['before']['matches']}
    new={m['reference_id'] for r in rows for m in r['counterfactual']['matches']}
    return {'revision':'REV-04E-05S3','plan_sha256':pin(PLAN),'s2_sha256':pin(S2),
        'scope':'EXPOSED_DRAFT_COUNTERFACTUAL_ONLY','approval':'NOT_EVALUATED','default_changed':False,
        'actual_queue':'Q','status_counts':dict(Counter(r['status'] for r in traces)),
        'metrics':metrics,'recovered':sorted(new-old),'lost':sorted(old-new),
        'ownership':traces,'rows':rows}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=json.loads(canonical(evaluate(a.pdf_root)))
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!='rows'},sort_keys=True))
    print(json.dumps({'remaining_misses':[m for row in r['rows'] for m in row['misses']]},sort_keys=True))
if __name__=='__main__':main()
