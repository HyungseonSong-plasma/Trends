"""Review-only detached-label seeds using a fixed local native-line neighborhood."""
from dataclasses import dataclass,replace
from document.equation_detector import _lines,_LABEL,_WORD,_FUNCTIONS,_intersection
from document.equation_context import _context
from document.equation_grouping import EquationLinePart,GroupedEquationCandidate
from document.equation_components import ComponentReport,_decide
from document.native_geometry import bounding_union,valid_bbox
from document.table_equation_context import _reconcile_with_tables,_identity,_refs,_overlap,_check,_source_identity

VERSION='0.1.0-experimental'
_MARKERS=frozenset('=∑∫≤≥≠≈')

@dataclass(frozen=True)
class SeedDecision:
    page:int
    label_ref:tuple[int,int]
    label:str
    disposition:str
    neighborhood:tuple[tuple[int,int],...]
    proposal:GroupedEquationCandidate|None=None
    legacy_conflicts:tuple[int,...]=()
    prototype_conflicts:tuple[int,...]=()
    competing_labels:tuple[tuple[int,int],...]=()

@dataclass(frozen=True)
class SeedReport:
    baseline:ComponentReport
    decisions:tuple[SeedDecision,...]
    version:str=VERSION

def _cy(box):return (box[1]+box[3])/2

def _gap(a,b,i):return max(0,a[i]-b[i+2],b[i]-a[i+2])

def _body_allowed(l,label_pattern=_LABEL):
    words=_WORD.findall(l.text)
    return bool(l.text.strip()) and not label_pattern.fullmatch(l.text.strip()) and len(words)<=5 and sum(w.casefold() not in _FUNCTIONS for w in words)<=2

def _neighborhood(label,labels,lines,blocked,gutter,label_pattern=_LABEL):
    b=label.bbox;h=b[3]-b[1];cy=_cy(b)
    left=max(0,b[0]-30*h)
    if gutter is not None:
        if b[2]<=gutter[0]:pass
        elif b[0]>=gutter[1]:left=max(left,gutter[1])
        else:return 'GUTTER_CONFLICT',(),()
    lo,hi=cy-1.6*h,cy+1.6*h
    for other in labels:
        if other.ref==label.ref or abs(other.bbox[0]-b[0])>h:continue
        oy=_cy(other.bbox)
        if oy==cy:return 'COMPETING_LABEL_BAND',(),()
        if oy<cy:lo=max(lo,(oy+cy)/2)
        else:hi=min(hi,(oy+cy)/2)
    nearby=tuple(l for l in lines if l.ref!=label.ref and
                 left<=l.bbox[0]<l.bbox[2]<=b[0]+0.1*h and lo<_cy(l.bbox)<hi)
    refs=tuple(l.ref for l in nearby)
    eligible=[l for l in nearby if l.ref not in blocked and _body_allowed(l,label_pattern)]
    selected={l.ref:l for l in eligible if _gap(l.bbox,b,0)<=10*h and _gap(l.bbox,b,1)<=0.75*h}
    while True:
        more=[l for l in eligible if l.ref not in selected and any(_gap(l.bbox,q.bbox,0)<=4*h and
              _gap(l.bbox,q.bbox,1)<=0.75*h for q in selected.values())]
        if not more:break
        selected.update((l.ref,l) for l in more)
    if not selected or not any(c in _MARKERS for l in selected.values() for c in l.text):
        return 'NO_MATH_SEED',refs,()
    group=tuple(sorted(selected.values(),key=lambda l:l.ref))+(label,)
    box=bounding_union([l.bbox for l in group]);used={l.ref for l in group}
    if any(l.ref not in used and _intersection(box,l.bbox)>0 for l in lines):
        return 'INTERVENING_OR_EXCLUDED_LINE',refs,()
    return 'PROPOSED',refs,group

def _page(document,raw,record,sha,tables,label_pattern=_LABEL,alias_only=False,*,neighborhood=_neighborhood):
    if raw.geometry.rotation!=0:return ()
    x0,y0,x1,y1=raw.geometry.cropbox
    lines=tuple(_lines(record['detail'],x1-x0,y1-y0));labels=tuple(l for l in lines if label_pattern.fullmatch(l.text.strip()))
    if not labels:return ()
    blocked=set(_context(lines,raw,record))
    raw_kinds={l['ordinal']:l['kind'] for l in record['semantic']['blocks']}
    exclusion=[b.bbox for b in raw.blocks if raw_kinds[b.ordinal] in ('caption','paragraph','section') and valid_bbox(b.bbox)]
    identity=(document.raw_run_id,document.structure_run_id,raw.number,record['raw_sha256'],record['detail_sha256'],sha)
    table_refs=set()
    for _,t in tables:
        if _source_identity(t['source'])!=identity:continue
        pieces=[p for row in t['rows'] for cell in row['cells'] for p in cell['pieces']]+[x['piece'] for x in t['headers']+t['groups']]
        table_refs.update(tuple(g['ref']) for p in pieces for g in p['glyphs'])
    for l in lines:
        if any(_intersection(l.bbox,b)>0 for b in exclusion) or any(g.ref in table_refs for g in l.glyphs):blocked.add(l.ref)
    gutter=record['semantic']['physical']['segmentation']['layout']['gutter']
    out=[]
    for label in labels:
        if alias_only and _LABEL.fullmatch(label.text.strip()):continue
        value=label_pattern.fullmatch(label.text.strip())[1].replace('∗','*')
        if label.ref in blocked:
            out.append(SeedDecision(raw.number,label.ref,value,'CONTEXT_BLOCKED',()));continue
        status,near,group=neighborhood(label,labels,lines,blocked,gutter,label_pattern)
        p=None
        if group:
            parts=tuple(EquationLinePart(l.ref,'LABEL' if l is label else 'BODY',l.text,l.glyphs,l.bbox,
                tuple(sorted(b.ordinal for b in raw.blocks if b.kind=='text' and valid_bbox(b.bbox) and _intersection(b.bbox,l.bbox)>0))) for l in group)
            p=GroupedEquationCandidate(*identity,parts,bounding_union([l.bbox for l in group]),value,'label_centered_neighborhood','REVIEW_ONLY',VERSION)
            _check(p,raw,record,sha,document)
        out.append(SeedDecision(raw.number,label.ref,value,status,near,p))
    return tuple(out)

def _classify(decisions,baseline):
    m=baseline.baseline;out=[]
    for d in decisions:
        p=d.proposal
        if p is None:out.append(d);continue
        def conflict(q):return _identity(p)==_identity(q) and (_refs(p)&_refs(q) or _overlap(p.bbox,q.bbox))
        legacy=tuple(i for i,q in enumerate(m.legacy) if conflict(q))
        proto=tuple(i for i,q in enumerate(m.prototype.candidates) if m.decisions[i].disposition!='TABLE_CELL_REVIEW' and conflict(q))
        others=tuple(q.label_ref for q in decisions if q is not d and q.proposal is not None and conflict(q.proposal))
        status='COMPETING_SEEDS' if others else 'EXISTING_CONFLICT' if legacy or proto else 'NEW_REVIEW'
        out.append(replace(d,disposition=status,legacy_conflicts=legacy,prototype_conflicts=proto,competing_labels=others))
    return tuple(out)

def detect_label_centered_seeds(document,raw_pages,configuration,evidence):
    snap=evidence.verify(document,raw_pages,configuration,_snapshot=True)
    return _detect_verified(document,raw_pages,snap)[0]

def _detect_verified(document,raw_pages,snap):
    m,tables=_reconcile_with_tables(document,raw_pages,snap)
    baseline=ComponentReport(m,tuple(_decide(i,m) for i in range(len(m.prototype.candidates))))
    decisions=tuple(d for p,r,s in zip(raw_pages,snap.pages,snap.manifest['page_sha256'],strict=True) for d in _page(document,p,r,s,tables))
    return SeedReport(baseline,_classify(decisions,baseline)),tables
