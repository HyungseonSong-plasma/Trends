"""Deterministic randomized graph search on immutable native-line features."""
from dataclasses import dataclass,asdict
from itertools import product
import random
from document.native_geometry import bounding_union

@dataclass(frozen=True)
class Line:
    ref:tuple
    bbox:tuple
    glyphs:frozenset
    label:str|None
    detached:bool
    words:int
    strict:bool
    extended:bool
    blocked:bool
    features:tuple=() # immutable native glyph features, W only

@dataclass(frozen=True)
class SourcePage:
    paper:str
    page:int
    width:float
    height:float
    gutter:tuple|None
    lines:tuple[Line,...]
    protected:tuple # (bbox, frozenset of native glyph refs)
    baseline:tuple # (candidate_id, normalized bbox)

def configs(plan):
    space=plan['space'];rng=random.Random(plan['seed']);keys=tuple(k for k in space if k!='family')
    groups=[]
    for family in space['family']:
        rows=[{'family':family,**dict(zip(keys,v,strict=True))} for v in product(*(space[k] for k in keys))]
        rng.shuffle(rows);groups.append(rows)
    n=plan['trials']
    if n>min(map(len,groups))*len(groups):raise ValueError('Search budget exceeds space')
    return tuple({'id':i,**groups[i%len(groups)][i//len(groups)]} for i in range(n))

def overlap(a,b):
    return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])
def gap(a,b,axis):return max(0,a[axis]-b[axis+2],b[axis]-a[axis+2])
def center(b):return (b[1]+b[3])/2
def height(b):return b[3]-b[1]
def column(b,g):
    if g is None:return 0
    return 0 if b[2]<=g[0] else 1 if b[0]>=g[1] else -1

def generate(page,c):
    lines=page.lines;g=page.gutter
    labels=[i for i,l in enumerate(lines) if l.detached and not l.blocked and column(l.bbox,g)>=0]
    body=[i for i,l in enumerate(lines) if not l.detached and not l.blocked and l.words<=c['word_limit'] and column(l.bbox,g)>=0]
    def marker(i):return lines[i].strict if c['seed_marker']=='strict' else lines[i].extended
    adjacency={i:set() for i in body};work=0
    for n,i in enumerate(body):
        a=lines[i].bbox
        for j in body[n+1:]:
            b=lines[j].bbox;work+=1
            if column(a,g)!=column(b,g):continue
            h=max(height(a),height(b))
            ox=max(0,min(a[2],b[2])-max(a[0],b[0]));oy=max(0,min(a[3],b[3])-max(a[1],b[1]))
            if (oy>=.25*min(height(a),height(b)) and gap(a,b,0)<=c['horizontal_gap']*h) or (
                    ox>=c['vertical_overlap']*min(a[2]-a[0],b[2]-b[0]) and gap(a,b,1)<=c['vertical_gap']*h):
                adjacency[i].add(j);adjacency[j].add(i)
    def reachable(roots,allowed):
        found=set(roots);pending=list(roots)
        while pending:
            if len(found)>24:return set()
            for j in sorted(adjacency[pending.pop()]&allowed-found):
                found.add(j);pending.append(j)
        return found
    groups=set()
    def emit(ids,label_index=None):
        if not ids or len(ids)>24 or not any(marker(i) for i in ids):return
        ids=set(ids)
        if label_index is not None:ids.add(label_index)
        if len(ids)>24:return
        if sum(lines[i].label is not None for i in ids)>1:return
        box=bounding_union([lines[i].bbox for i in sorted(ids)])
        if column(box,g)<0:return
        # A union may not consume unselected native lines, including blocked lines.
        if any(i not in ids and overlap(box,l.bbox) for i,l in enumerate(lines)):return
        groups.add(tuple(sorted(ids)))
    if c['family'] in ('label','hybrid'):
        for j in labels:
            z=lines[j].bbox;h=height(z);cy=center(z)
            allowed={i for i in body if column(lines[i].bbox,g)==column(z,g)
                and lines[i].bbox[2]<=z[0]+.1*h and gap(lines[i].bbox,z,0)<=30*h
                and abs(center(lines[i].bbox)-cy)<c['radius']*h}
            # Nearest label midpoints prevent cross-equation groups.
            for k in labels:
                b=lines[k].bbox
                if k==j or column(b,g)!=column(z,g) or abs(b[0]-z[0])>h:continue
                y=center(b)
                if y==cy:allowed=set();break
                allowed={i for i in allowed if (center(lines[i].bbox)-(y+cy)/2)*(cy-y)>0}
            roots={i for i in allowed if marker(i) and gap(lines[i].bbox,z,0)<=12*h}
            if roots:emit(reachable(roots,allowed),j)
    if c['family'] in ('bottom_up','hybrid'):
        for i in body:
            if not marker(i):continue
            a=lines[i].bbox;h=height(a)
            allowed={j for j in body if column(lines[j].bbox,g)==column(a,g) and abs(center(lines[j].bbox)-center(a))<c['radius']*h}
            ids=reachable({i},allowed)
            if not ids:continue
            box=bounding_union([lines[j].bbox for j in sorted(ids)])
            candidates=[j for j in labels if column(lines[j].bbox,g)==column(box,g) and lines[j].bbox[0]>=box[2]-.1*h
                and gap(lines[j].bbox,box,0)<=12*h and abs(center(lines[j].bbox)-center(box))<=h]
            if len(candidates)>1:continue
            emit(ids,candidates[0] if candidates else None)
    result=[]
    for ids in sorted(groups):
        box=bounding_union([lines[i].bbox for i in ids])
        glyphs=frozenset(g for i in ids for g in lines[i].glyphs)
        if len(glyphs)!=sum(len(lines[i].glyphs) for i in ids):raise ValueError('Duplicate native glyph')
        if glyphs:result.append((ids,box,glyphs))
    return result,work

def additions(page,proposals):
    # Conservative additive path only. Keep ALL old hypotheses protected.
    eligible=[p for p in proposals if not any(overlap(p[1],b) or p[2]&g for b,g in page.protected)]
    return [p for p in eligible if not any(p is not q and (overlap(p[1],q[1]) or p[2]&q[2]) for q in eligible)]

def pareto(rows):
    def vector(r):return (-r['discovery']['tp'],r['discovery']['fp'],r['work'])
    vs=[vector(r) for r in rows]
    return [r for i,r in enumerate(rows) if not any(i!=j and all(a<=b for a,b in zip(v,vs[i])) and v!=vs[i] for j,v in enumerate(vs))]
