"""Candidate agreement and ownership selection without reference data."""
from itertools import combinations
from document.native_geometry import bounding_union
from verification.algorithm_search.search import additions,overlap,column

def configurations(plan):
    pool=sorted(plan['pool'],key=lambda c:c['id'])
    out=[]
    for size in range(1,plan['max_members']+1):
        for subset in combinations(pool,size):
            if len({c['family'] for c in subset})!=size:continue
            policies=[('exact',1,'abstain')] if size==1 else [
                (support,votes,conflict) for support in ('exact','containment80')
                for votes in range(1,size+1) for conflict in ('abstain','vote_dominance','containment_dominance')]
            for support,votes,conflict in policies:
                out.append({'id':len(out),'members':tuple(c['id'] for c in subset),
                    'support':support,'votes':votes,'conflict':conflict})
    return tuple(out)

def labels(page,p):
    return tuple((page.lines[i].ref,page.lines[i].label) for i in p[0] if page.lines[i].label is not None)

def conflict(a,b):
    return bool(a[2]&b[2]) or overlap(a[1],b[1])

def verify_candidate(page,p):
    ids,box,glyphs=p
    if not ids or len(ids)>24 or tuple(sorted(set(ids)))!=ids or any(i<0 or i>=len(page.lines) for i in ids):
        raise ValueError('Invalid native line membership')
    ls=[page.lines[i] for i in ids]
    if any(l.blocked for l in ls) or len(labels(page,p))>1 or column(box,page.gutter)<0:
        raise ValueError('Blocked context, label or gutter')
    expected=frozenset(g for l in ls for g in l.glyphs)
    if not expected or glyphs!=expected or len(expected)!=sum(len(l.glyphs) for l in ls):
        raise ValueError('Invalid glyph ownership')
    if box!=bounding_union([l.bbox for l in ls]) or any(i not in ids and overlap(box,l.bbox) for i,l in enumerate(page.lines)):
        raise ValueError('Invalid source bbox')
    if any(overlap(box,b) or glyphs&g for b,g in page.protected):
        raise ValueError('Protected hypothesis conflict')
    return p

def supports(page,target,other,mode):
    if target==other:return True
    return (mode=='containment80' and other[2]<target[2] and
        set(other[0])<set(target[0]) and labels(page,target)==labels(page,other) and
        5*len(other[2])>=4*len(target[2]))

def prepare_candidates(page,raw):
    """Each member independently passes legacy additive guards."""
    return tuple(verify_candidate(page,p) for p in additions(page,raw))

def select(page,c,by_member,families):
    if len(set(c['members']))!=len(c['members']) or len({families[i] for i in c['members']})!=len(c['members']):
        raise ValueError('Duplicate family vote')
    candidates=sorted({p for i in c['members'] for p in by_member[i]},key=lambda p:p[0])
    votes={}
    for p in candidates:
        supporters=tuple(i for i in c['members'] if any(supports(page,p,q,c['support']) for q in by_member[i]))
        if len(supporters)>=c['votes']:votes[p]=supporters
    def wins(p,q):
        if c['conflict']=='vote_dominance':return len(votes[p])>len(votes[q])
        if c['conflict']=='containment_dominance':
            return (q[2]<p[2] and set(q[0])<set(p[0]) and labels(page,p)==labels(page,q) and len(votes[p])>=len(votes[q]))
        return False
    retained=[p for p in votes if all(p==q or not conflict(p,q) or wins(p,q) for q in votes)]
    if any(conflict(p,q) for i,p in enumerate(retained) for q in retained[i+1:]):
        raise ValueError('Unresolved retained conflict')
    return tuple((p,votes[p]) for p in retained)
