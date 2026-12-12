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

def membership(old,new):
    if _identity(old)!=_identity(new):return {'relation':'SOURCE_MISMATCH'}
    a,b=_glyph_map(old),_glyph_map(new)
    if a is None or b is None:return {'relation':'DUPLICATE_GLYPHS'}
    shared=a.keys()&b.keys();lost=a.keys()-b.keys();added=b.keys()-a.keys()
    drift={k for k in shared if a[k]!=b[k]}
    relation=('GLYPH_MISMATCH' if drift else 'GEOMETRY_ONLY' if not shared and _overlap(old.bbox,new.bbox)
        else 'DISJOINT' if not shared else 'EQUAL_MEMBERSHIP' if not lost and not added
        else 'STRICT_SUBSET' if not lost else 'NEW_IS_SUBSET' if not added else 'PARTIAL_OVERLAP')
    return {'relation':relation,'old_count':len(a),'new_count':len(b),'shared_count':len(shared),
        'lost_refs':tuple(sorted(lost)),'added_refs':tuple(sorted(added)),'mismatched_refs':tuple(sorted(drift)),
        'bbox_overlap':_overlap(old.bbox,new.bbox)}

def preference(new,owners,competing=False):
    # Each owner contains the actual source object, queue membership and table evidence.
    targets=[o for o in owners if o['preferred']]
    if competing:return 'COMPETING_SEED'
    if len(targets)!=1:return 'NONUNIQUE_TARGET'
    if any(o['table'] for o in owners):return 'TABLE_CONTEXT'
    if new.status!='REVIEW_ONLY' or any(o['object'].status not in ('PROVISIONAL','REVIEW_ONLY') or
            (o['key'].kind!='label-seed' and o['object'].status!='PROVISIONAL') or
            any(getattr(p,'mapping','MATCH_NONWHITESPACE')!='MATCH_NONWHITESPACE' for p in o['object'].parts)
            for o in owners):return 'TARGET_STATUS'
    if not new.label or any(o['object'].label not in (None,new.label) for o in owners):return 'LABEL_MISMATCH'
    labels=[p for p in new.parts if p.role=='LABEL']
    literal=_PATTERN.fullmatch(labels[0].text.strip()) if len(labels)==1 else None
    if not literal or literal[1].replace('∗','*')!=new.label:return 'INVALID_LABEL_PART'
    if any(o['membership']['relation']!='STRICT_SUBSET' for o in owners):return 'UNSAFE_SOURCE_RELATION'
    prior={g.ref for o in owners for p in o['object'].parts for g in p.glyphs}
    body={g.ref for p in new.parts if p.role=='BODY' for g in p.glyphs if g.text.strip()}
    if not body-prior:return 'NO_ADDED_BODY'
    return 'PREFERRED_REVIEW'

def inspect(report):
    q=report.baseline.baseline;m=q.baseline.baseline.baseline
    keys=[QueueKey('legacy',i) for i in range(len(m.legacy))]+[QueueKey('prototype',i) for i in range(len(m.prototype.candidates))]
    keys += [QueueKey('label-seed',i) for i,d in enumerate(q.baseline.decisions) if d.proposal is not None]
    output=[]
    for i,d in enumerate(report.decisions):
        new=d.proposal
        if new is None:continue
        owners=[]
        for k in keys:
            old=_object(q.baseline,k)
            if not _conflict(new,old):continue
            table=k.kind=='prototype' and bool(m.decisions[k.index].links)
            owners.append({'key':k,'object':old,'preferred':k in q.preferred,'table':table,'membership':membership(old,new)})
        status=preference(new,owners,bool(d.competing_labels) or d.disposition=='COMPETING_SEEDS')
        # Retain all source conflicts, including inactive hypotheses.
        output.append({'index':i,'page':d.page,'label':d.label,'s2_disposition':d.disposition,'status':status,
            'targets':tuple(o['key'] for o in owners if o['preferred']),
            'owners':[{**{k:v for k,v in o.items() if k!='object'},'label':o['object'].label,
                'status':o['object'].status} for o in owners]})
    accepted=[r for r in output if r['status']=='PREFERRED_REVIEW']
    for row in accepted:
        if any(other is not row and (set(row['targets'])&set(other['targets']) or
                _conflict(report.decisions[row['index']].proposal,report.decisions[other['index']].proposal))
                for other in accepted):row['status']='COMPETING_TRIAL'
    return output

def serializable_trace(row):
    return {**row,'targets':[asdict(k) for k in row['targets']],
        'owners':[{**o,'key':asdict(o['key'])} for o in row['owners']]}

def evaluate(root):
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
