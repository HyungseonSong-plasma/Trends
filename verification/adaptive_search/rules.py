"""Reference-free page routing and candidate filtering."""
from itertools import product
from dataclasses import dataclass
from verification.ensemble_search.selection import verify_candidate,conflict

def configurations(plan):
    keys=tuple(plan['gates'])
    return tuple({'id':i,'route':r,**dict(zip(keys,values,strict=True))}
        for i,(r,values) in enumerate((r,v) for r in plan['routes'] for v in product(*(plan['gates'][k] for k in keys))))

def route_features(page):
    lines=[l for l in page.lines if not l.blocked]
    return {'gutter':page.gutter is not None,'labels2':sum(l.detached for l in lines)>=2,
        'markers4':sum(l.strict and not l.detached for l in lines)>=4,'always':True}
def route(page_features,r):
    return r['yes'] if page_features[r['test']] else r['no']

@dataclass(frozen=True)
class Evidence:
    labeled:bool
    families:tuple
    body_lines:int
    words:int
    markers:int

def describe(page,p,safe,families):
    verify_candidate(page,p)
    lines=[page.lines[i] for i in p[0]]
    body=[l for l in lines if not l.detached]
    return Evidence(any(l.label is not None for l in lines),
        tuple(sorted({families[i] for i,ps in safe.items() if p in ps})),
        len(body),sum(l.words for l in body),sum(l.strict for l in body))

def reasons(e,c):
    failed=[]
    label=e.labeled;agree=len(e.families)>=2
    policy=c['label_support']
    if not {'all':True,'label':label,'agreement2':agree,'label_or_agreement2':label or agree}[policy]:
        failed.append('LABEL_OR_AGREEMENT')
    if e.body_lines==0 or e.body_lines>c['max_body_lines']:failed.append('BODY_COUNT')
    if c['max_mean_words'] is not None and e.words>c['max_mean_words']*e.body_lines:failed.append('WORD_LIMIT')
    if e.markers<c['min_strict_fraction']*e.body_lines:failed.append('MARKER_FRACTION')
    return tuple(failed)

def screen(c,features,proposals):
    selected=route(features,c['route'])
    return selected,tuple((p,e,reasons(e,c)) for p,e in proposals[selected])

def complexity(c):
    return sum((c['label_support']!='all',c['max_mean_words'] is not None,
        c['min_strict_fraction']!=0,c['max_body_lines']!=24))
