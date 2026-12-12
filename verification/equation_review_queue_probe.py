"""S4 opt-in queue replay against frozen S3, no promotion or independent acceptance."""
import argparse,json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from document.equation_review_queue import select_review_queue,review_object
from document.evidence import canonical,digest
from verification.equation_multiline_components_probe import evaluate as replay
from verification.reference_localization import ROOT,load,pin,need,match,summarize
from verification.reference_review import inputs,normalize

PLAN=ROOT/'rev04e05s4/evaluation_plan.json'
S3=ROOT/'rev04e05s3/result.json'
def evaluate(root):
    old=load(S3);_,pages=inputs();frozen={(x['paper'],x['page']):x for x in old['rows']}
    rows=[];decisions=[]
    def observe(ident,raw,r):
        source=digest(canonical(asdict(r)))
        q=select_review_queue(r);need(q==select_review_queue(r),'Queue nondeterminism')
        need(q.original==r.baseline.baseline.preferred and len(q.original)==len(q.preferred),'Queue cardinality or source drift')
        for d in q.decisions:
            decisions.append({'paper':ident,**asdict(d)})
        by_page={p.number:p for p in raw}
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];p=by_page[n];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            refs=[o for o in page['objects'] if o['kind']=='equation']
            def compact(keys):
                out=[]
                for k in keys:
                    o=review_object(q,k)
                    if o.page==n:out.append({'object_id':f'{ident}-'+('equation' if k.kind=='legacy' else k.kind)+f'-{k.index}','bbox':normalize(o.bbox,w,h),'label':o.label})
                return out
            order={'legacy':0,'prototype':1,'label-seed':2}
            keys=sorted(zip(q.original,q.preferred,strict=True),key=lambda pair:(order[pair[0].kind],pair[0].index))
            before=match(refs,compact([x for x,_ in keys]));after=match(refs,compact([y for _,y in keys]))
            expected=frozen[ident,n]
            need(json.loads(canonical(before))==expected['before'],'Q drift')
            if not any(d.disposition=='ALIAS_CONFLICT' for d in q.decisions):
                need(json.loads(canonical(after))==expected['counterfactual'],'S3 preference replay drift')
            rows.append({'paper':ident,'page':n,'before':before,'after':after})
        need(source==digest(canonical(asdict(r))),'Original evidence changed')
    prior=replay(root,observe=observe)
    need(len(rows)==21 and prior['metrics']['before']==old['metrics']['before'],'Scope drift')
    b={m['reference_id'] for row in rows for m in row['before']['matches']}
    a={m['reference_id'] for row in rows for m in row['after']['matches']}
    need(not b-a,'Previously matched reference lost')
    metrics={k:summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}) for k in ('before','after')}
    return {'revision':'REV-04E-05S4','plan_sha256':pin(PLAN),'s3_sha256':pin(S3),'scope':'OPT_IN_REVIEW_QUEUE',
        'approval':'NOT_EVALUATED','default_changed':False,'metrics':metrics,'recovered':sorted(a-b),'lost':sorted(b-a),
        'decisions':decisions,'counts':dict(Counter(d['disposition'] for d in decisions)),'rows':rows}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!='rows'},sort_keys=True))
if __name__=='__main__':main()
