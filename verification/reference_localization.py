"""Source-only draft localization diagnostics. No scientific accuracy or acceptance claim."""
import argparse
from collections import Counter
import hashlib
import json
from math import isfinite
from pathlib import Path

ROOT=Path(__file__).resolve().parent
FOLDER=ROOT/'rev04e04'
KINDS=('equation','table','figure')


def need(ok,message):
    if not ok: raise ValueError(message)


def load(path):
    def unique(pairs):
        out={}
        for k,v in pairs:
            need(k not in out,'Duplicate JSON key')
            out[k]=v
        return out
    return json.loads(path.read_text(encoding='utf-8'),object_pairs_hook=unique)


def pin(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def valid_box(b):
    return (isinstance(b,(list,tuple)) and len(b)==4 and
            all(type(v) in (float,int) and isfinite(v) for v in b) and
            0<=b[0]<b[2]<=1000 and 0<=b[1]<b[3]<=1000)


def validate(plan,draft,manifest):
    need(plan['schema_version']==draft['schema_version']=='1.0','Unsupported annotation contract')
    need(plan['revision']==draft['revision']=='REV-04E-04','Wrong revision')
    need(draft['annotation_status']=='DRAFT_VISUAL' and draft['review_status']=='NOT_EVALUATED','Unexpected review status')
    need(plan['matching']['iou_threshold']==0.5 and tuple(plan['types'])==KINDS,'Unexpected matching policy')
    eligible={r[0]:r for r in manifest['papers'] if r[2] in ('regression','development')}
    expected={(p['id'],p['page'],p['sha256']) for p in plan['pages']}
    need(len(expected)==len(plan['pages'])==len(eligible),'Duplicate or missing planned pages')
    need(expected=={(r[0],(r[3]+1)//2,r[5]) for r in eligible.values()},'Selection differs from frozen middle-page rule')
    actual={(p['id'],p['page'],p['sha256']) for p in draft['pages']}
    need(actual==expected and len(actual)==len(draft['pages']),'Reference page scope mismatch')
    ids=set()
    for p in draft['pages']:
        need(type(p['page']) is int and p['rotation']==0 and p['visible_page_points']==[612,792],'Unsupported reference frame')
        need(set(p['coverage'])==set(KINDS) and all(v in ('COMPLETE','PARTIAL','NOT_EVALUATED') for v in p['coverage'].values()),'Invalid coverage')
        for o in p['objects']:
            need(set(o)=={'object_id','kind','label','bbox'},'Invalid reference fields')
            need(isinstance(o['object_id'],str) and o['object_id'] and o['object_id'] not in ids,'Duplicate reference identity')
            ids.add(o['object_id'])
            need(o['kind'] in KINDS and p['coverage'][o['kind']]!='NOT_EVALUATED','Invalid reference type')
            need(o['label'] is None or isinstance(o['label'],str),'Invalid label')
            need(valid_box(o['bbox']) and all(type(v) is int for v in o['bbox']),'Invalid reference bbox')


def iou(a,b):
    inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return inter/((a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter)


def match(refs,candidates,threshold=0.5):
    """Maximum cardinality, deterministic tie order; not maximum total IoU."""
    for seq in (refs,candidates):
        need(len({o['object_id'] for o in seq})==len(seq),'Duplicate matching identity')
        need(all(valid_box(o['bbox']) for o in seq),'Invalid matching bbox')
    edges={i:sorted([(iou(r['bbox'],c['bbox']),j) for j,c in enumerate(candidates)
                     if iou(r['bbox'],c['bbox'])>=threshold],key=lambda x:(-x[0],x[1])) for i,r in enumerate(refs)}
    owners={}
    def augment(i,seen):
        for _,j in edges[i]:
            if j in seen: continue
            seen.add(j)
            if j not in owners or augment(owners[j],seen):
                owners[j]=i
                return True
        return False
    for i in range(len(refs)): augment(i,set())
    pairs=[{'reference_id':refs[i]['object_id'],'candidate_id':candidates[j]['object_id'],
            'iou':round(iou(refs[i]['bbox'],candidates[j]['bbox']),6)} for j,i in sorted(owners.items())]
    matched_r={p['reference_id'] for p in pairs};matched_c={p['candidate_id'] for p in pairs}
    return {'tp':len(pairs),'fp':len(candidates)-len(pairs),'fn':len(refs)-len(pairs),
            'matches':pairs,'unmatched_references':[r['object_id'] for r in refs if r['object_id'] not in matched_r],
            'unmatched_candidates':[c['object_id'] for c in candidates if c['object_id'] not in matched_c]}


def summarize(counts):
    t,f,n=(counts[k] for k in ('tp','fp','fn'))
    return {**counts,'precision':t/(t+f) if t+f else None,'recall':t/(t+n) if t+n else None}


def evaluate(pdf_root,plan,draft,manifest):
    validate(plan,draft,manifest)
    return _evaluate_validated(pdf_root,draft,manifest)


def _evaluate_validated(pdf_root,draft,manifest):
    from document.integrated_parser import IntegratedParser
    from document.scientific_objects import extract_scientific_objects
    from reader.pdf_reader import PDFReader,horizontal_fragments
    sources={r[0]:r for r in manifest['papers']}
    rows=[]
    active_id=None
    for p in draft['pages']:
        ident,name,role,count,size,sha=sources[p['id']]
        if active_id!=ident:
            path=pdf_root/name
            need(path.stat().st_size==size and pin(path)==sha,'Source PDF mismatch: '+ident)
            reader,parser=PDFReader(),IntegratedParser()
            inputs=tuple((page,d,horizontal_fragments(d)) for page,d in reader.pages_with_detail(path))
            raw=tuple(page for page,_,_ in inputs)
            need(len(raw)==count,'Page count mismatch')
            doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inputs)
            result=extract_scientific_objects(doc,raw,parser.configuration(),e)
            active_id=ident
        page=next(x for x in raw if x.number==p['page'])
        x0,y0,x1,y1=page.geometry.cropbox
        need(page.geometry.rotation==0 and [x1-x0,y1-y0]==p['visible_page_points'],'Coordinate frame mismatch')
        for kind in KINDS:
            refs=[o for o in p['objects'] if o['kind']==kind]
            candidates=[]
            for i,o in enumerate(getattr(result,kind+'s')):
                if o.page!=p['page']:continue
                b=o.bbox
                normalized=[1000*b[0]/(x1-x0),1000*b[1]/(y1-y0),
                            1000*b[2]/(x1-x0),1000*b[3]/(y1-y0)]
                candidates.append({'object_id':f'{ident}-{kind}-{i}','bbox':normalized,'status':o.status})
            row={'paper':ident,'page':p['page'],'kind':kind,'coverage':p['coverage'][kind],
                 'reference_count':len(refs),'candidate_count':len(candidates),'candidates':candidates}
            if row['coverage']=='COMPLETE':
                row.update(match(refs,candidates))
                row['evaluation']='DRAFT_DIAGNOSTIC'
            else:row['evaluation']='NOT_EVALUATED'
            rows.append(row)
    metrics={}
    for kind in KINDS:
        included=[r for r in rows if r['kind']==kind and r['evaluation']=='DRAFT_DIAGNOSTIC']
        counts={k:sum(r[k] for r in included) for k in ('tp','fp','fn')}
        metrics[kind]=summarize(counts)
        metrics[kind]['complete_page_scopes']=len(included)
    return {'scope':'single-reviewer source visual draft, not adjudicated accuracy',
            'pages':len(draft['pages']),'page_type_scopes':len(rows),
            'reference_objects':sum(len(p['objects']) for p in draft['pages']),
            'metrics':metrics,'rows':rows,'transcription_fidelity':'NOT_EVALUATED',
            'scientific_accuracy':'NOT_EVALUATED','acceptance':'NOT_EVALUATED'}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    plan=FOLDER/'annotation_plan.json';draft=FOLDER/'reference_draft.json'
    r=evaluate(a.pdf_root,load(plan),load(draft),load(ROOT/'rev04c'/'corpus_subset.json'))
    r.update(plan_sha256=pin(plan),reference_sha256=pin(draft))
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))

if __name__=='__main__':main()
