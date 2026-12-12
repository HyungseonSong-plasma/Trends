"""Typed native-glyph relation hypotheses; not an expression parser."""
from dataclasses import dataclass
from statistics import median
from document.native_geometry import bounding_union
from .search import column,gap,center,height,overlap
from .layout_clusters import _eligible

@dataclass(frozen=True)
class Feature:
    ref:tuple
    bbox:tuple
    origin:tuple
    role:str

def glyph_role(text):
    if not text.strip():return 'space'
    if text in '=≤≥≠≈≡':return 'relation'
    if text in '−-–—―¯_':return 'bar'
    if text in '+±∓×÷·*/∑∫∂√∏→↔':return 'operator'
    if text in '([{⟨':return 'open'
    if text in ')]}⟩':return 'close'
    if text.isdigit():return 'digit'
    if text.isalpha():return 'symbol'
    return 'other'

def features(glyphs):
    return tuple(Feature(g.ref,g.bbox,g.origin,glyph_role(g.text)) for g in glyphs)

def _xover(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))
def _math(l):
    return any(g.role in ('relation','operator','bar','digit','open','close') for g in l.features)
def _significant(l):
    return tuple(g for g in l.features if g.role!='space')
def _baseline(l):
    gs=_significant(l)
    return median(g.origin[1] for g in gs) if gs else center(l.bbox)
def _size(l):
    gs=_significant(l)
    return median(height(g.bbox) for g in gs) if gs else height(l.bbox)

def typed_relations(page,c):
    lines=page.lines
    ids=_eligible(page,c)
    # Precompute feature summaries; no annotation or reference access.
    gs={i:_significant(lines[i]) for i in ids}
    sizes={i:_size(lines[i]) for i in ids}
    baselines={i:_baseline(lines[i]) for i in ids}
    roles={i:{g.role for g in gs[i]} for i in ids}
    edges=set();work=0
    profile=c['relation_profile']
    for n,i in enumerate(ids):
        a=lines[i].bbox
        for j in ids[n+1:]:
            b=lines[j].bbox;work+=1
            if column(a,page.gutter)!=column(b,page.gutter):continue
            h=max(sizes[i],sizes[j])
            # An operator must appear on the facing line edge, not just somewhere nearby.
            left,right=(i,j) if a[0]<=b[0] else (j,i)
            lf,rf=gs[left],gs[right]
            bridge=(lf and rf and (lf[-1].role in ('relation','operator','bar','open') or rf[0].role in ('relation','operator','bar','close')))
            if bridge and gap(a,b,0)<=c['horizontal_gap']*h and abs(baselines[i]-baselines[j])<=.35*h:
                edges.add(('operator_bridge',(i,j)))
            if profile=='baseline':continue
            small,large=(i,j) if sizes[i]<sizes[j] else (j,i)
            s,t=lines[small].bbox,lines[large].bbox
            # Distinct small native run on the right side of a larger base.
            dy=baselines[small]-baselines[large]
            if (sizes[small]<=c['script_ratio']*sizes[large] and
                .15*sizes[large]<=abs(dy)<=c['vertical_gap']*sizes[large] and
                t[0]<=s[0]<=t[2]+.5*sizes[large] and
                gap(s,t,0)<=.5*sizes[large] and roles[small]&{'symbol','digit'}):
                edges.add(('superscript' if dy<0 else 'subscript',(i,j)))
            if profile=='full':
                # Complementary delimiter runs spanning the same vertical extent.
                if 'open' in roles[left] and 'close' in roles[right] and gap(a,b,0)<=c['horizontal_gap']*h and abs(center(a)-center(b))<=.5*h:
                    enclosed=tuple(k for k in ids if k not in (i,j) and column(lines[k].bbox,page.gutter)==column(a,page.gutter)
                        and lines[left].bbox[0]<=lines[k].bbox[0] and lines[k].bbox[2]<=lines[right].bbox[2]
                        and abs(center(lines[k].bbox)-center(bounding_union([a,b])))<=.5*h)
                    if enclosed:edges.add(('bracket_enclosure',tuple(sorted((i,j,*enclosed)))))
    if profile!='baseline':
        for i in ids:
            a=lines[i].bbox
            # Only a dedicated native bar run: no inferred bar from empty space.
            if not gs[i] or roles[i]!={'bar'}:continue
            bar=bounding_union([g.bbox for g in gs[i]])
            if bar[2]-bar[0]<2*height(bar):continue
            above=[];below=[]
            for j in ids:
                if i==j:continue
                b=lines[j].bbox;work+=1
                if column(a,page.gutter)!=column(b,page.gutter):continue
                h=max(sizes[i],sizes[j])
                if _xover(bar,b)<.5*min(bar[2]-bar[0],b[2]-b[0]):continue
                if gap(bar,b,1)>c['vertical_gap']*h:continue
                if b[3]<=bar[3] and center(b)<center(bar):above.append(j)
                if b[1]>=bar[1] and center(b)>center(bar):below.append(j)
            # Ambiguous numerator/denominator is not resolved by arbitrary choice.
            if len(above)==len(below)==1:
                edges.add(('fraction',tuple(sorted((i,above[0],below[0])))))
    return tuple(sorted(edges)),work

def analyze(page,c):
    lines=page.lines;g=page.gutter
    ids=_eligible(page,c);edges,work=typed_relations(page,c)
    adj={i:set() for i in ids}
    for _,members in edges:
        for i in members:adj[i].update(set(members)-{i})
    groups=[];seen=set()
    for i in ids:
        if i in seen:continue
        group={i};pending=[i];seen.add(i)
        while pending:
            for j in sorted(adj[pending.pop()]-seen):
                group.add(j);seen.add(j);pending.append(j)
        groups.append(tuple(sorted(group)))
    labels=[i for i,l in enumerate(lines) if l.detached and not l.blocked and column(l.bbox,g)>=0]
    result=[];evidence={}
    for group in groups:
        members=set(group)
        if len(members)>24:continue
        related=tuple((kind,rs) for kind,rs in edges if set(rs)<=members)
        box=bounding_union([lines[i].bbox for i in group]);h=max(height(lines[i].bbox) for i in group)
        attached=[j for j in labels if column(lines[j].bbox,g)==column(box,g) and lines[j].bbox[0]>=box[2]-.1*h
            and gap(lines[j].bbox,box,0)<=12*h and abs(center(lines[j].bbox)-center(box))<=c['label_tolerance']*h]
        if len(attached)>1:continue
        seeded=any(lines[i].strict or any(f.role=='relation' for f in lines[i].features) for i in group)
        if not (seeded or related or (c['seed_policy']=='label_or_relation' and (attached or any(lines[i].label is not None for i in group)) and any(_math(lines[i]) for i in group))):continue
        members.update(attached)
        if len(members)>24 or sum(lines[i].label is not None for i in members)>1:continue
        key=tuple(sorted(members));box=bounding_union([lines[i].bbox for i in key])
        if column(box,g)<0 or any(i not in members and overlap(box,l.bbox) for i,l in enumerate(lines)):continue
        glyphs=frozenset(r for i in key for r in lines[i].glyphs)
        if len(glyphs)!=sum(len(lines[i].glyphs) for i in key):raise ValueError('Duplicate native glyph')
        if glyphs:
            result.append((key,box,glyphs))
            evidence[key]=related
    retained=[p for p in result if not any(p is not q and (p[2]&q[2] or overlap(p[1],q[1])) for q in result)]
    return retained,work,{p[0]:evidence[p[0]] for p in retained}

def generate_structure(page,c):
    result,work,_=analyze(page,c)
    return result,work
