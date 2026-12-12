"""Line-level agglomerative clustering and whitespace partition experiments."""
from heapq import heappush,heappop
from statistics import median
from .search import column,gap,center,height,overlap
from .density import distance
from document.native_geometry import bounding_union

def agglomerate(ids,boxes,linkage,metric,threshold):
    """Deterministic Lance-Williams updates for single/complete/average linkage."""
    active={i:(i,) for i in sorted(ids)}
    costs={};heap=[];work=0
    def key(i,j):return (min(i,j),max(i,j))
    def put(i,j,d):
        k=key(i,j);costs[k]=d;heappush(heap,(d,*k))
    for n,i in enumerate(sorted(ids)):
        for j in sorted(ids)[n+1:]:
            put(i,j,distance(boxes[i],boxes[j],metric));work+=1
    nxt=max(active,default=-1)+1
    while heap:
        d,i,j=heappop(heap)
        if i not in active or j not in active:continue
        if d>threshold:break
        a,b=active.pop(i),active.pop(j)
        for k in sorted(active):
            x,y=costs.pop(key(i,k)),costs.pop(key(j,k))
            z=min(x,y) if linkage=='single' else max(x,y) if linkage=='complete' else (len(a)*x+len(b)*y)/(len(a)+len(b))
            put(nxt,k,z)
        costs.pop(key(i,j))
        active[nxt]=tuple(sorted(a+b));nxt+=1
    return tuple(sorted(active.values())),work

def projection_cut(ids,boxes,axis):
    """Return largest empty interval between merged projections, then lower coordinate."""
    order=sorted(ids,key=lambda i:(boxes[i][axis],boxes[i][axis+2],i))
    if len(order)<2:return None,0
    end=boxes[order[0]][axis+2];best=None;work=0
    for n,i in enumerate(order[1:],1):
        start=boxes[i][axis];work+=1
        if start>end:
            candidate=(start-end,end,n)
            if best is None or candidate[0]>best[0]:best=candidate
        end=max(end,boxes[i][axis+2])
    if best is None:return None,work
    d,_,n=best
    return (d,tuple(sorted(order[:n])),tuple(sorted(order[n:]))),work

def xy_partition(ids,boxes,c):
    pending=[tuple(sorted(ids))] if ids else [];out=[];work=0
    while pending:
        group=pending.pop();h=median(height(boxes[i]) for i in group)
        candidates=[]
        for axis,threshold in ((0,c['x_gap']),(1,c['y_gap'])):
            cut,w=projection_cut(group,boxes,axis);work+=w
            if cut is not None and cut[0]>=threshold*h:
                candidates.append((axis,cut[0]/(threshold*h),cut))
        if not candidates:out.append(group);continue
        policy=c['axis_policy']
        _,_,cut=min(candidates,key=lambda a:(-a[1],a[0]) if policy=='largest' else (a[0] if policy=='x_first' else -a[0],))
        pending.extend((cut[1],cut[2]))
    return tuple(sorted(out)),work

def _eligible(page,c):
    lines=page.lines;g=page.gutter
    return [i for i,l in enumerate(lines) if not l.detached and not l.blocked and l.words<=c['word_limit'] and column(l.bbox,g)>=0]

def _proposals(page,c,groups):
    """Shared conservative post-filter; independent of draft annotations."""
    lines=page.lines;g=page.gutter
    labels=[i for i,l in enumerate(lines) if l.detached and not l.blocked and column(l.bbox,g)>=0]
    result=[]
    for group in groups:
        ids=set(group)
        if not ids or len(ids)>24 or not any(lines[i].strict if c['seed_marker']=='strict' else lines[i].extended for i in ids):continue
        box=bounding_union([lines[i].bbox for i in sorted(ids)])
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
    return [p for p in result if not any(p is not q and (p[2]&q[2] or overlap(p[1],q[1])) for q in result)]

def _partition(page,c,split):
    body=_eligible(page,c);boxes={i:page.lines[i].bbox for i in body}
    groups=[];work=0
    for col in sorted({column(boxes[i],page.gutter) for i in body}):
        ids=[i for i in body if column(boxes[i],page.gutter)==col]
        part,w=split(ids,boxes,c);groups.extend(part);work+=w
    return _proposals(page,c,sorted(groups)),work

def generate_hierarchy(page,c):
    return _partition(page,c,lambda ids,boxes,c:agglomerate(ids,boxes,c['linkage'],c['metric'],c['threshold']))

def generate_xy(page,c):return _partition(page,c,xy_partition)
