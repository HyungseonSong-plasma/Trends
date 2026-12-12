"""Source-preserving primitives in unrotated native PDF page coordinates."""
from collections import Counter
from dataclasses import dataclass,asdict
from math import isfinite
from statistics import median
import pymupdf
from document.evidence import canonical,digest
from document.native_geometry import valid_bbox,bounding_union

def encode(value):
    """JSON-compatible lossless representation of supported native API values."""
    if isinstance(value,(pymupdf.Point,pymupdf.Rect,pymupdf.Quad,pymupdf.Matrix)):
        return {'native_type':type(value).__name__,'values':[encode(x) for x in value]}
    if isinstance(value,dict):
        return {k:encode(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):
        return [encode(v) for v in value]
    if isinstance(value,float) and not isfinite(value):
        return {'nonfinite_float':repr(value)}
    if value is None or isinstance(value,(str,int,float,bool)):
        return value
    raise TypeError('Unsupported native evidence type: '+type(value).__name__)

def hash_native(value):return digest(canonical(encode(value)))

def finite_tuple(value,n):
    return isinstance(value,(tuple,list)) and len(value)==n and all(isinstance(x,(int,float)) and isfinite(x) for x in value)

@dataclass(frozen=True)
class Span:
    ref:tuple
    source:str
    font:str|None
    size:float|None
    flags:int|None
    color:int|None
    ascender:float|None
    descender:float|None

@dataclass(frozen=True)
class Glyph:
    ref:tuple
    char:str|None
    bbox:tuple|None
    origin:tuple|None
    direction:tuple|None
    wmode:int|None
    synthetic:bool|None
    source:str
    reasons:tuple

@dataclass(frozen=True)
class VectorPath:
    index:int
    seqno:int|None
    bbox:tuple|None
    kinds:tuple
    source:str

@dataclass(frozen=True)
class SymbolRun:
    refs:tuple
    span_ref:tuple
    bbox:tuple
    baseline:float

@dataclass(frozen=True)
class Inventory:
    spans:tuple
    glyphs:tuple
    vectors:tuple
    runs:tuple
    detail_sha256:str
    vector_sha256:str

def glyphs_from_detail(detail,w,h):
    spans=[];glyphs=[]
    for bi,block in enumerate(detail['blocks']):
        for li,line in enumerate(block.get('lines',())):
            direction=tuple(line['dir']) if finite_tuple(line.get('dir'),2) else None
            mode=line.get('wmode')
            for si,span in enumerate(line['spans']):
                ident=(bi,li,si)
                meta={k:v for k,v in span.items() if k!='chars'}
                size=span.get('size')
                size=size if isinstance(size,(float,int)) and isfinite(size) else None
                spans.append(Span(ident,canonical(encode(meta)),span.get('font'),size,span.get('flags'),
                    span.get('color'),span.get('ascender'),span.get('descender')))
                for ci,ch in enumerate(span['chars']):
                    b=tuple(ch['bbox']) if finite_tuple(ch.get('bbox'),4) else None
                    o=tuple(ch['origin']) if finite_tuple(ch.get('origin'),2) else None
                    char=ch.get('c');reasons=[]
                    if not isinstance(char,str) or not char:reasons.append('INVALID_CHAR')
                    elif not char.strip():reasons.append('WHITESPACE')
                    if b is None or not valid_bbox(b):reasons.append('INVALID_BBOX')
                    elif not (0<=b[0]<b[2]<=w and 0<=b[1]<b[3]<=h):reasons.append('OUTSIDE_CROP')
                    if o is None:reasons.append('INVALID_ORIGIN')
                    if direction!=(1,0) or mode!=0:reasons.append('NONHORIZONTAL')
                    if size is None or size<=0:reasons.append('INVALID_SIZE')
                    glyphs.append(Glyph((*ident,ci),char,b,o,direction,mode,ch.get('synthetic'),canonical(encode(ch)),tuple(reasons)))
    return tuple(spans),tuple(glyphs)

def vectors_from_drawings(drawings):
    out=[]
    for i,d in enumerate(drawings):
        rect=d.get('rect')
        b=tuple(rect) if rect is not None and finite_tuple(tuple(rect),4) else None
        out.append(VectorPath(i,d.get('seqno'),b,tuple(x[0] for x in d['items']),canonical(encode(d))))
    return tuple(out)

def build_runs(spans,glyphs):
    sizes={s.ref:s.size for s in spans}
    by_span={s.ref:[] for s in spans}
    for g in glyphs:by_span[g.ref[:3]].append(g)
    out=[]
    for ident,gs in by_span.items():
        usable=[g for g in gs if not g.reasons]
        if not usable:continue
        h=median(g.bbox[3]-g.bbox[1] for g in usable)
        current=[]
        def emit():
            if current:
                out.append(SymbolRun(tuple(g.ref for g in current),ident,
                    bounding_union([g.bbox for g in current]),median(g.origin[1] for g in current)))
                current.clear()
        for g in gs:
            if g.reasons:
                emit();continue
            if current:
                prev=current[-1]
                if g.bbox[0]-prev.bbox[2]>1.5*h or abs(g.origin[1]-prev.origin[1])>.25*sizes[ident] or g.origin[0]<prev.origin[0]:
                    emit()
            current.append(g)
        emit()
    return tuple(out)

def build(detail,drawings,w,h):
    spans,glyphs=glyphs_from_detail(detail,w,h)
    return Inventory(spans,glyphs,vectors_from_drawings(drawings),build_runs(spans,glyphs),
        hash_native(detail),hash_native(drawings))

def verify(inventory,detail,drawings,w,h):
    """Check exact source coordinates, metadata and partition, not scientific truth."""
    if inventory.detail_sha256!=hash_native(detail) or inventory.vector_sha256!=hash_native(drawings):
        raise ValueError('Snapshot drift')
    raw_spans={};raw_glyphs={}
    for bi,b in enumerate(detail['blocks']):
        for li,l in enumerate(b.get('lines',())):
            for si,s in enumerate(l['spans']):
                k=(bi,li,si);raw_spans[k]=(l,s)
                for ci,c in enumerate(s['chars']):raw_glyphs[(*k,ci)]=c
    if len(inventory.spans)!=len(raw_spans) or {s.ref for s in inventory.spans}!=set(raw_spans):
        raise ValueError('Span partition drift')
    if len(inventory.glyphs)!=len(raw_glyphs) or {g.ref for g in inventory.glyphs}!=set(raw_glyphs):
        raise ValueError('Glyph partition drift')
    for s in inventory.spans:
        raw=raw_spans[s.ref][1]
        if s.source!=canonical(encode({k:v for k,v in raw.items() if k!='chars'})):
            raise ValueError('Span source drift')
    for g in inventory.glyphs:
        ch=raw_glyphs[g.ref]
        if g.source!=canonical(encode(ch)) or g.char!=ch.get('c'):
            raise ValueError('Glyph source drift')
    if (inventory.spans,inventory.glyphs)!=glyphs_from_detail(detail,w,h):
        raise ValueError('Primitive field drift')
    if len(inventory.vectors)!=len(drawings) or any(v.index!=i or v.source!=canonical(encode(d)) for i,(v,d) in enumerate(zip(inventory.vectors,drawings,strict=True))):
        raise ValueError('Vector source drift')
    if inventory.vectors!=vectors_from_drawings(drawings):raise ValueError('Vector field drift')
    by_ref={g.ref:g for g in inventory.glyphs}
    members=[r for run in inventory.runs for r in run.refs]
    expected={g.ref for g in inventory.glyphs if not g.reasons}
    if len(members)!=len(set(members)) or set(members)!=expected:
        raise ValueError('Run partition drift')
    for run in inventory.runs:
        gs=[by_ref[r] for r in run.refs]
        if any(g.ref[:3]!=run.span_ref for g in gs) or run.bbox!=bounding_union([g.bbox for g in gs]) or run.baseline!=median(g.origin[1] for g in gs):
            raise ValueError('Run geometry drift')
    if inventory.runs!=build_runs(inventory.spans,inventory.glyphs):raise ValueError('Run rule drift')
    return True

def statistics(inv):
    spans={s.ref:s for s in inv.spans}
    usable=[g for g in inv.glyphs if not g.reasons]
    fonts=Counter((spans[g.ref[:3]].font,spans[g.ref[:3]].size) for g in usable)
    gap=[];prev=None
    for g in usable:
        if prev is not None and prev.ref[:3]==g.ref[:3] and g.ref[-1]==prev.ref[-1]+1 and g.bbox[0]>=prev.bbox[2]:
            gap.append((g.bbox[0]-prev.bbox[2])/spans[g.ref[:3]].size)
        prev=g
    baselines=sorted({g.origin[1] for g in usable})
    sep=[b-a for a,b in zip(baselines,baselines[1:]) if b>a]
    ordered=sorted(fonts.items(),key=lambda x:(-x[1],str(x[0][0]),x[0][1]))
    return {'raw_chars':len(inv.glyphs),'usable_nonspace_horizontal':len(usable),'spans':len(inv.spans),
        'runs':len(inv.runs),'excluded':len(inv.glyphs)-len(usable),
        'reasons':dict(Counter(x for g in inv.glyphs for x in g.reasons)),
        'vector_paths':len(inv.vectors),'vector_items':dict(Counter(k for p in inv.vectors for k in p.kinds)),
        'degenerate_vector_paths':sum(p.bbox is not None and (p.bbox[0]==p.bbox[2] or p.bbox[1]==p.bbox[3]) for p in inv.vectors),
        'font_size_counts':[{'font':k[0],'size':k[1],'count':n} for k,n in ordered],
        'median_nonnegative_gap_over_size':median(gap) if gap else None,
        'median_distinct_baseline_separation_points':median(sep) if sep else None}
