"""Review-only native equation component reconstruction; no mathematical AST."""
from collections import defaultdict
from dataclasses import dataclass
from statistics import median
from document.equations import Glyph
from document.native_geometry import BBox, GlyphRef, bounding_union, valid_bbox
from document.table_equation_context import ReconciliationReport,_reconcile_verified,_identity

VERSION='0.1.0-experimental'

@dataclass(frozen=True)
class NativeComponent:
    line_ref:tuple[int,int]
    role:str
    glyphs:tuple[Glyph,...]
    added_refs:tuple[GlyphRef,...]
    bbox:BBox

@dataclass(frozen=True)
class ComponentRelation:
    first:tuple[int,int]
    second:tuple[int,int]
    horizontal_overlap:float
    origin_y_delta:float

@dataclass(frozen=True)
class ComponentProposal:
    candidate_index:int
    legacy_index:int
    label:str
    components:tuple[NativeComponent,...]
    relations:tuple[ComponentRelation,...]
    bbox:BBox
    status:str='REVIEW_ONLY'

@dataclass(frozen=True)
class ComponentDecision:
    candidate_index:int
    disposition:str
    proposal:ComponentProposal|None=None

@dataclass(frozen=True)
class ComponentReport:
    baseline:ReconciliationReport
    decisions:tuple[ComponentDecision,...]
    version:str=VERSION

def _glyph_map(o):
    gs=[g for p in o.parts for g in p.glyphs]
    if len(gs)!=len({g.ref for g in gs}):return None
    return {g.ref:g for g in gs}

def _decide(i,report):
    o=report.prototype.candidates[i];d=report.decisions[i]
    def refuse(reason):return ComponentDecision(i,reason)
    if d.disposition=='TABLE_CELL_REVIEW':return refuse('TABLE_CONTEXT')
    if len(d.legacy_conflicts)!=1:return refuse('NO_UNIQUE_LEGACY_ANCHOR')
    j=d.legacy_conflicts[0];l=report.legacy[j]
    if _identity(o)!=_identity(l):return refuse('SOURCE_MISMATCH')
    if o.label is None or o.label!=l.label:return refuse('LABEL_MISMATCH')
    if l.status!='PROVISIONAL' or any(p.mapping!='MATCH_NONWHITESPACE' for p in l.parts):
        return refuse('UNVERIFIED_ANCHOR_MEMBERSHIP')
    g=_glyph_map(o);a=_glyph_map(l)
    if g is None or a is None:return refuse('DUPLICATE_GLYPHS')
    if not g or not g.keys()<a.keys() or any(g[k]!=a[k] for k in g):return refuse('NOT_STRICT_SOURCE_SUBSET')
    added=a.keys()-g.keys()
    for objects,skip in ((report.legacy,j),(report.prototype.candidates,i)):
        for k,x in enumerate(objects):
            if k!=skip and _identity(x)==_identity(o) and any(y.ref in added for p in x.parts for y in p.glyphs):
                return refuse('ADDED_GLYPH_CONFLICT')
    by=defaultdict(list)
    for ref in sorted(a):by[ref[:2]].append(a[ref])
    components=[]
    for line,gs in sorted(by.items()):
        if not all(valid_bbox(x.bbox) for x in gs):return refuse('INVALID_GEOMETRY')
        new=tuple(x.ref for x in gs if x.ref in added)
        text=''.join(x.text for x in gs).strip()
        role=('LABEL_LITERAL' if text==f'({o.label})' else 'EXISTING_BODY' if not new else
              'ADDED_UNRESOLVED' if len(new)==len(gs) else 'MIXED_MEMBERSHIP')
        components.append(NativeComponent(line,role,tuple(gs),new,bounding_union([x.bbox for x in gs])))
    relations=tuple(ComponentRelation(x.line_ref,y.line_ref,
        max(0,min(x.bbox[2],y.bbox[2])-max(x.bbox[0],y.bbox[0])),
        median(g.origin[1] for g in y.glyphs)-median(g.origin[1] for g in x.glyphs))
        for k,x in enumerate(components) for y in components[k+1:])
    p=ComponentProposal(i,j,o.label,tuple(components),relations,bounding_union([x.bbox for x in components]))
    return ComponentDecision(i,'COMPONENT_REVIEW',p)

def reconstruct_equation_components(document,raw_pages,configuration,evidence):
    snap=evidence.verify(document,raw_pages,configuration,_snapshot=True)
    baseline=_reconcile_verified(document,raw_pages,snap)
    return ComponentReport(baseline,tuple(_decide(i,baseline) for i in range(len(baseline.prototype.candidates))))
