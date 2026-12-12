"""Deterministic DBSCAN with conservative ambiguous border abstention."""
from math import hypot
from .search import column,gap,center,height,overlap
from document.native_geometry import bounding_union

def clusters(neighbors,min_samples):
    core={i for i,ns in neighbors.items() if len(ns)>=min_samples}
    seen=set();groups=[]
    for i in sorted(core):
        if i in seen:continue
        group={i};seen.add(i);pending=[i]
        while pending:
            for j in sorted(neighbors[pending.pop()]&core-seen):
                seen.add(j);group.add(j);pending.append(j)
        groups.append(group)
    # Border membership is deterministic; ambiguous borders invalidate
    # touching clusters instead of assigning by arbitrary input order.
    invalid=set()
    for i in sorted(set(neighbors)-core):
        hits=[k for k,g in enumerate(groups) if neighbors[i]&g&core]
        if len(hits)==1:groups[hits[0]].add(i)
        elif len(hits)>1:invalid.update(hits)
    return tuple(tuple(sorted(g)) for k,g in enumerate(groups) if k not in invalid)

def distance(a,b,metric):
    h=max(height(a),height(b))
    if metric=='center_l2':
        dx=(a[0]+a[2]-b[0]-b[2])/2;dy=center(a)-center(b)
        return hypot(dx,dy)/h
    dx,dy=gap(a,b,0),gap(a,b,1)
    return (dx+dy if metric=='gap_l1' else hypot(dx,dy))/h

def generate_density(page,c):
    lines=page.lines;g=page.gutter
    labels=[i for i,l in enumerate(lines) if l.detached and not l.blocked and column(l.bbox,g)>=0]
    body=[i for i,l in enumerate(lines) if not l.detached and not l.blocked and l.words<=c['word_limit'] and column(l.bbox,g)>=0]
    neighbors={i:{i} for i in body};work=0
    for n,i in enumerate(body):
        a=lines[i].bbox
        for j in body[n+1:]:
            b=lines[j].bbox;work+=1
            if column(a,g)==column(b,g) and distance(a,b,c['metric'])<=c['epsilon']:
                neighbors[i].add(j);neighbors[j].add(i)
    result=[]
    for group in clusters(neighbors,c['min_samples']):
        ids=set(group)
        if len(ids)>24 or not any(lines[i].strict if c['seed_marker']=='strict' else lines[i].extended for i in ids):continue
        box=bounding_union([lines[i].bbox for i in group])
        if column(box,g)<0:continue
        h=max(height(lines[i].bbox) for i in ids)
        attached=[j for j in labels if column(lines[j].bbox,g)==column(box,g) and lines[j].bbox[0]>=box[2]-.1*h
            and gap(lines[j].bbox,box,0)<=12*h and abs(center(lines[j].bbox)-center(box))<=c['label_tolerance']*h]
        if len(attached)>1:continue
        ids.update(attached)
        if len(ids)>24 or sum(lines[i].label is not None for i in ids)>1:continue
        box=bounding_union([lines[i].bbox for i in sorted(ids)])
        if column(box,g)<0 or any(i not in ids and overlap(box,l.bbox) for i,l in enumerate(lines)):continue
        glyphs=frozenset(glyph for i in ids for glyph in lines[i].glyphs)
        if len(glyphs)!=sum(len(lines[i].glyphs) for i in ids):raise ValueError('Duplicate native glyph')
        if glyphs:result.append((tuple(sorted(ids)),box,glyphs))
    # Do not select two clusters competing for the same detached label/area.
    return [p for p in result if not any(p is not q and (p[2]&q[2] or overlap(p[1],q[1])) for q in result)],work
