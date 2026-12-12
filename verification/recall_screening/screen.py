"""Native-source gates and independent cached reference matching."""
from itertools import product
from dataclasses import dataclass
from verification.recall_first.generation import Pool,line_groups,windows
from verification.algorithm_search.search import column
from verification.reference_localization import iou
from verification.reference_review import normalize

def configurations(plan):
    keys=tuple(plan['space'])
    return tuple({'id':i,**dict(zip(keys,v,strict=True))} for i,v in enumerate(product(*(plan['space'][k] for k in keys))))

@dataclass(frozen=True)
class Features:
    lines:int
    extended:bool
    strict:bool
    labels:int
    words:int
    blocked:int
    within_column:bool

def features(page,key,item):
    ls=[page.lines[i] for i in item['lines']]
    return Features(len(ls),any(l.extended for l in ls),any(l.strict for l in ls),
        sum(l.label is not None for l in ls),sum(l.words for l in ls),sum(l.blocked for l in ls),
        column(key[1],page.gutter)>=0)

def passes(f,k,v):
    if k=='max_lines':return f.lines<=v
    if k=='seed':return {'all':True,'extended_or_label':f.extended or f.labels>0,'strict_or_label':f.strict or f.labels>0,'label':f.labels>0}[v]
    if k=='mean_words':return v is None or f.words<=v*f.lines
    if k=='blocked':return {'all':True,'not_all_blocked':f.blocked<f.lines,'none_blocked':f.blocked==0}[v]
    if k=='gutter':return v=='all' or f.within_column
    if k=='labels':return v=='all' or f.labels<=1
    raise ValueError('Unknown gate')

def generate(page):
    pool=Pool(page)
    for seq in line_groups(page):
        for ids in windows(seq,24):pool.add_lines(ids,'line')
    keys=sorted(pool.items)
    fs=[features(page,k,pool.items[k]) for k in keys]
    return pool,keys,fs

def masks(fs,space):
    return {k:{v:int.from_bytes(bytes_mask(fs,k,v),'little') for v in vs} for k,vs in space.items()}
def bytes_mask(fs,k,v):
    out=bytearray((len(fs)+7)//8)
    for i,f in enumerate(fs):
        if passes(f,k,v):out[i//8]|=1<<(i%8)
    return out

def kept_mask(ms,c,n):
    out=(1<<n)-1
    for k,vs in ms.items():out&=vs[c[k]]
    return out

def edges(refs,boxes):
    # Geometry belongs only to the evaluator, never to the screening predicate.
    out=[]
    for r in refs:
        pairs=[(iou(r['bbox'],b),j) for j,b in enumerate(boxes)]
        out.append(tuple(j for v,j in sorted(pairs,key=lambda x:(-x[0],x[1])) if v>=.5))
    return tuple(out)

def matching(es,mask):
    owners={};covered=0
    eligible=[tuple(j for j in e if mask>>j&1) for e in es]
    def augment(i,seen):
        for j in eligible[i]:
            if j in seen:continue
            seen.add(j)
            if j not in owners or augment(owners[j],seen):
                owners[j]=i
                return True
        return False
    for i,e in enumerate(eligible):
        covered+=bool(e)
        augment(i,set())
    return covered,owners

def complexity(c):
    neutral={'max_lines':24,'seed':'all','mean_words':None,'blocked':'all','gutter':'all','labels':'all'}
    return sum(c[k]!=v for k,v in neutral.items())
