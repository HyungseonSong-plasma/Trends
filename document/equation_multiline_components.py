"""Opt-in bounded native component graph; no default extraction or queue mutation."""
from dataclasses import dataclass,replace
from document.equation_detector import _WORD,_FUNCTIONS,_intersection
from document.equation_label_seeds import _cy,_gap,_body_allowed,_MARKERS,_detect_verified,_page,SeedDecision
from document.equation_containment import prefer_containing_seeds,PreferredQueue
from document.equation_unicode_labels import _PATTERN,_protect,AliasReport
from document.native_geometry import bounding_union

VERSION='0.1.0-experimental'

def _vertical_link(a,b,lines,h):
    left=max(a.bbox[0],b.bbox[0]);right=min(a.bbox[2],b.bbox[2])
    if right-left<.5*min(a.bbox[2]-a.bbox[0],b.bbox[2]-b.bbox[0]):return False
    if _gap(a.bbox,b.bbox,1)>h:return False
    upper,lower=sorted((a,b),key=lambda q:_cy(q.bbox))
    if any(q.ref not in (a.ref,b.ref) and upper.bbox[3]<_cy(q.bbox)<lower.bbox[1] and
           min(right,q.bbox[2])>max(left,q.bbox[0]) for q in lines):return False
    return True

def component_neighborhood(label,labels,lines,blocked,gutter,label_pattern=_PATTERN):
    b=label.bbox;h=b[3]-b[1];cy=_cy(b)
    if label.ref in blocked:return 'CONTEXT_BLOCKED',(),()
    left=max(0,b[0]-30*h)
    if gutter is not None:
        if b[2]<=gutter[0]:pass
        elif b[0]>=gutter[1]:left=max(left,gutter[1])
        else:return 'GUTTER_CONFLICT',(),()
    lo,hi=cy-4*h,cy+4*h
    for other in labels:
        if other.ref==label.ref or abs(other.bbox[0]-b[0])>h:continue
        oy=_cy(other.bbox)
        if oy==cy:return 'COMPETING_LABEL_BAND',(),()
        if oy<cy:lo=max(lo,(oy+cy)/2)
        else:hi=min(hi,(oy+cy)/2)
    nearby=tuple(l for l in lines if l.ref!=label.ref and
        left<=l.bbox[0]<l.bbox[2]<=b[0]+.1*h and lo<_cy(l.bbox)<hi)
    refs=tuple(l.ref for l in nearby)
    eligible=[l for l in nearby if l.ref not in blocked and _body_allowed(l,label_pattern)]
    def inner(l):return cy-1.6*h<_cy(l.bbox)<cy+1.6*h
    def compact(l):return all(w.casefold() in _FUNCTIONS for w in _WORD.findall(l.text))
    selected={l.ref:l for l in eligible if inner(l) and _gap(l.bbox,b,0)<=10*h and _gap(l.bbox,b,1)<=.75*h}
    while True:
        if len(selected)>24:return 'COMPONENT_LIMIT',refs,()
        more=[]
        for l in eligible:
            if l.ref in selected:continue
            if any((inner(l) and inner(q) and _gap(l.bbox,q.bbox,0)<=4*h and min(l.bbox[3],q.bbox[3])>max(l.bbox[1],q.bbox[1]))
                or (compact(l) and _vertical_link(l,q,lines,h)) for q in selected.values()):
                more.append(l)
        if not more:break
        selected.update((l.ref,l) for l in more)
    if not selected or not any(c in _MARKERS for l in selected.values() for c in l.text):
        return 'NO_MATH_SEED',refs,()
    if all(inner(l) for l in selected.values()):return 'NO_EXTENSION',refs,()
    group=tuple(sorted(selected.values(),key=lambda l:l.ref))+(label,)
    box=bounding_union([l.bbox for l in group]);used={l.ref for l in group}
    if any(l.ref not in used and _intersection(box,l.bbox)>0 for l in lines):
        return 'INTERVENING_OR_EXCLUDED_LINE',refs,()
    return 'PROPOSED',refs,group

@dataclass(frozen=True)
class ComponentReconstructionReport:
    baseline:AliasReport
    decisions:tuple[SeedDecision,...]
    version:str=VERSION

def inspect_multiline_components(document,raw_pages,configuration,evidence):
    snap=evidence.verify(document,raw_pages,configuration,_snapshot=True)
    original,tables=_detect_verified(document,raw_pages,snap)
    q=prefer_containing_seeds(original)
    args=tuple(zip(raw_pages,snap.pages,snap.manifest['page_sha256'],strict=True))
    aliases=tuple(d for raw,record,sha in args for d in _page(document,raw,record,sha,tables,_PATTERN,alias_only=True))
    r=AliasReport(q,_protect(aliases,q))
    candidates=tuple(d for raw,record,sha in args for d in _page(document,raw,record,sha,tables,_PATTERN,neighborhood=component_neighborhood))
    candidates=tuple(replace(d,proposal=replace(d.proposal,reason='bounded_component_graph',version=VERSION)) if d.proposal else d for d in candidates)
    return ComponentReconstructionReport(r,_protect(candidates,q))
