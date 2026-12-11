"""Frozen synthetic equation contract diagnostics against the actual legacy parser."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from verification.reference_localization import load,pin,need

PLAN=Path(__file__).resolve().parent/'rev04e05a'/'fixture_plan.json'

def validate(plan):
    need(plan['schema_version']=='1.0' and plan['revision']=='REV-04E-05A','Wrong fixture contract')
    frame=plan['frame'];w,h=frame['width'],frame['height']
    need(type(w) is int and type(h) is int and w>0 and h>0 and frame['rotation']==0,'Invalid frame')
    cases=plan['cases'];ids=set()
    need(bool(cases),'Empty case matrix')
    for case in cases:
        ident=case['id'];need(isinstance(ident,str) and ident not in ids,'Duplicate case ID');ids.add(ident)
        refs=set()
        for bi,block in enumerate(case['blocks']):
            need(bool(block),'Empty block')
            for li,line in enumerate(block):
                b=line['bbox'];t=line['text']
                need(isinstance(t,str) and bool(t.strip()),'Empty synthetic line')
                need(len(b)==4 and all(type(x) is int for x in b) and 0<=b[0]<b[2]<=w and 0<=b[1]<b[3]<=h,'Invalid line geometry')
                refs.add((bi,li))
        used=set()
        for e in case['expected']:
            rr=[tuple(x) for x in e['lines']]
            need(bool(rr) and all(len(x)==2 and all(type(i) is int for i in x) for x in rr),'Invalid oracle reference')
            need(len(rr)==len(set(rr)) and set(rr)<=refs and not set(rr)&used,'Invalid or reused oracle reference')
            used.update(rr)
            need(e['label'] is None or isinstance(e['label'],str) and bool(e['label']),'Invalid oracle label')
        if 'ambiguous' in case:
            a=case['ambiguous'];body=[tuple(x) for x in a['body']]
            need(not case['expected'] and bool(body) and len(set(body))==len(body) and set(body)<=refs,'Invalid ambiguous body')
            need(a['allowed']=='ABSTAIN_OR_EXPLICIT_AMBIGUOUS_NO_UNIQUE_CLAIM' and len(set(a['alternatives']))==len(a['alternatives'])>=2,'Invalid ambiguity policy')
    return len(cases)

def fixture(case,frame):
    from core.contracts import Page,PageGeometry,RawBlock
    from document.integrated_parser import IntegratedParser
    from document.native_geometry import bounding_union
    w,h=frame['width'],frame['height'];box=(0,0,w,h)
    blocks=[];native=[]
    for bi,group in enumerate(case['blocks']):
        bbox=bounding_union([l['bbox'] for l in group])
        blocks.append(RawBlock(bi,'text',bbox,'\n'.join(l['text'] for l in group)))
        lines=[]
        for line in group:
            x0,y0,x1,y1=line['bbox'];t=line['text'];dx=(x1-x0)/len(t)
            chars=[{'c':ch,'bbox':(x0+j*dx,y0,x0+(j+1)*dx,y1),'origin':(x0+j*dx,y1-1)} for j,ch in enumerate(t)]
            lines.append({'bbox':line['bbox'],'spans':[{'chars':chars}]})
        native.append({'bbox':bbox,'lines':lines})
    p=Page(1,'\n'.join(b.text for b in blocks),PageGeometry(0,box,box,box),tuple(blocks))
    parser=IntegratedParser();doc,_,e=parser.parse('synthetic-'+case['id'],'raw-'+case['id'],(p,),((p,{'blocks':native},()),))
    return doc,(p,),parser.configuration(),e

def compare(case,observed):
    # Full native line coverage is required on synthetic cases; a candidate with
    # additional native lines is not a match. No dependence on output order.
    if 'ambiguous' in case:
        a=case['ambiguous'];body={tuple(x) for x in a['body']}
        ok=not observed or all(o['status']=='AMBIGUOUS' and o['label'] in [None,*a['alternatives']] and body<=set(map(tuple,o['lines'])) for o in observed)
        return 'MATCH' if ok else 'UNSAFE_UNIQUE_CLAIM'
    def key(o):return (o['label'],tuple(sorted(map(tuple,o['lines']))))
    expected=Counter(key(o) for o in case['expected'])
    actual=Counter(key(o) for o in observed)
    if actual==expected and all(o['status']=='PROVISIONAL' and o.get('exact_glyph_coverage',False) for o in observed):
        return 'MATCH'
    if not expected:return 'FALSE_POSITIVE'
    if not actual:return 'FALSE_NEGATIVE'
    return 'MEMBERSHIP_LABEL_OR_STATUS_MISMATCH'

def run(plan):
    from document.equations import extract_equations
    from document.evidence import canonical,digest
    validate(plan);rows=[]
    for case in plan['cases']:
        args=fixture(case,plan['frame'])
        before=digest(canonical([asdict(args[0]),[asdict(p) for p in args[1]],args[2],asdict(args[3])]))
        result=extract_equations(*args)
        observed=[]
        for o in result:
            refs=[g.ref for p in o.parts for g in p.glyphs]
            lines=sorted({r[:2] for r in refs})
            expected_refs={(bi,li,0,i) for bi,li in lines for i in range(len(case['blocks'][bi][li]['text']))}
            observed.append({'label':o.label,'lines':lines,'status':o.status,'bbox':o.bbox,
                'exact_glyph_coverage':len(refs)==len(set(refs)) and set(refs)==expected_refs,
                'raw_ordinals':[p.raw_ordinal for p in o.parts]})
        need(before==digest(canonical([asdict(args[0]),[asdict(p) for p in args[1]],args[2],asdict(args[3])])),'Source mutation')
        rows.append({'id':case['id'],'family':case['family'],'expected':case['expected'],
                     'observed':observed,'classification':compare(case,observed)})
    return {'scope':'synthetic legacy behavior vs frozen future design oracle; not acceptance',
            'plan_sha256':pin(PLAN),'cases':len(rows),'rows':rows,
            'counts':dict(sorted(Counter(r['classification'] for r in rows).items())),
            'product_changed':False,'external_review':'NOT_EVALUATED','acceptance':'NOT_EVALUATED'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run(load(PLAN))
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))

if __name__=='__main__':main()
