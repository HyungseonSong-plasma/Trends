"""Non-destructive reconciliation of existing MuPDF observations."""
from dataclasses import dataclass
from collections import defaultdict,Counter
from math import floor,isfinite
import re
from math_engine.source import PageIR,digest,require,valid_box
from reader.page_ir_adapter import adapt,_path_geometry,_unicode

PREFIX=re.compile(r"^[A-Z]{6}\+")
TOLERANCE=.05

def font_key(name):
    return PREFIX.sub("",name) if isinstance(name,str) else None

def font_options(name,rows):
    exact=tuple(i for i,r in enumerate(rows) if name and name==r[3])
    if exact:
        return "EXACT_NAME",exact
    key=font_key(name)
    return "SUBSET_NAME",tuple(i for i,r in enumerate(rows) if key and key==font_key(r[3]))

@dataclass(frozen=True)
class TextObservation:
    id: str
    text: str | None
    font: str | None
    origin: tuple
    bbox: tuple
    glyph_id: int | None
    synthetic: bool | None
    size: float | None
    seqno: int | None
    paint_type: int | None

@dataclass(frozen=True)
class FontLink:
    trace_id: str
    method: str
    resource_ids: tuple[str,...]

@dataclass(frozen=True)
class RawLink:
    trace_id: str
    raw_ids: tuple[str,...]
    status: str
    unicode_relation: str

@dataclass(frozen=True)
class PathObservation:
    id: str
    rect: tuple
    geometry: tuple | None
    width: float | None
    paint_type: str | None
    stroke_opacity: float | None
    fill_opacity: float | None
    seqno: int | None
    dashes: str | None
    close_path: bool | None
    stroke: tuple | None
    fill: tuple | None
    status: str

@dataclass(frozen=True)
class EvidenceBundle:
    page: PageIR
    trace: tuple[TextObservation,...]
    raw: tuple[TextObservation,...]
    font_links: tuple[FontLink,...]
    raw_links: tuple[RawLink,...]
    paths: tuple[PathObservation,...]
    counts: tuple[tuple[str,int],...]
    version: str="1.0"
    @property
    def id(self):
        return digest(self)

def finite_origin(o):
    return len(o)==2 and all(isfinite(x) for x in o)

def pair(trace,raw):
    grid=defaultdict(list)
    def cell(o):
        return floor(o[0]/TOLERANCE),floor(o[1]/TOLERANCE)
    for q in raw:
        if finite_origin(q.origin) and font_key(q.font):
            grid[(*cell(q.origin),font_key(q.font))].append(q)
    candidates={}
    inverse=Counter()
    raw_map={q.id:q for q in raw}
    for t in trace:
        hits=[]
        if finite_origin(t.origin) and font_key(t.font):
            x,y=cell(t.origin)
            for dx in (-1,0,1):
                for dy in (-1,0,1):
                    for q in grid.get((x+dx,y+dy,font_key(t.font)),()):
                        if max(abs(a-b) for a,b in zip(t.origin,q.origin))<=TOLERANCE:
                            hits.append(q.id)
        hits=tuple(sorted(hits))
        candidates[t.id]=hits
        inverse.update(hits)
    out=[]
    for t in trace:
        ids=candidates[t.id]
        mutual=len(ids)==1 and inverse[ids[0]]==1
        relation="NOT_EVALUATED"
        if mutual:
            q=raw_map[ids[0]]
            relation="UNKNOWN" if t.text is None or q.text is None else "AGREE" if t.text==q.text else "DISAGREE"
        out.append(RawLink(t.id,ids,"MUTUAL_UNIQUE" if mutual else "AMBIGUOUS" if ids else "UNMATCHED",relation))
    return tuple(out)

def path_observation(i,d):
    box=tuple(d["rect"])
    geometry=_path_geometry(d["items"])
    status="POSITIVE_AREA" if valid_box(box) else "DEGENERATE_BOUNDS" if len(box)==4 and all(isfinite(x) for x in box) and box[0]<=box[2] and box[1]<=box[3] else "INVALID_BOUNDS"
    return PathObservation(str(i),box,geometry,d.get("width"),d.get("type"),d.get("stroke_opacity"),d.get("fill_opacity"),
                           d.get("seqno"),d.get("dashes"),d.get("closePath"),tuple(d["color"]) if d.get("color") is not None else None,
                           tuple(d["fill"]) if d.get("fill") is not None else None,status)

def integrate(page,sha):
    old=adapt(page,sha)
    trace=[]
    raw=[]
    for si,s in enumerate(page.get_texttrace()):
        for ci,(cp,gid,origin,bbox) in enumerate(s["chars"]):
            trace.append(TextObservation(f"{si}:{ci}",_unicode(cp),s.get("font"),tuple(origin),tuple(bbox),gid,None,s.get("size"),s.get("seqno"),s.get("type")))
    from reader.pdf_reader import PDFReader
    for bi,b in enumerate(PDFReader._detail(page)["blocks"]):
        for li,l in enumerate(b.get("lines",())):
            for si,s in enumerate(l["spans"]):
                for ci,c in enumerate(s["chars"]):
                    raw.append(TextObservation(f"{bi}:{li}:{si}:{ci}",c.get("c"),s.get("font"),tuple(c["origin"]),tuple(c["bbox"]),None,c.get("synthetic"),s.get("size"),None,None))
    rows=page.get_fonts(full=True)
    cache={}
    fonts=[]
    for t in trace:
        if t.font not in cache:
            cache[t.font]=font_options(t.font,rows)
        method,ids=cache[t.font]
        fonts.append(FontLink(t.id,method if ids else "NO_NAME_MATCH",tuple(str(i) for i in ids)))
    links=pair(trace,raw)
    paths=tuple(path_observation(i,d) for i,d in enumerate(page.get_drawings()))
    c=Counter(dict(old.counts))
    c.update(all_trace=len(trace),all_raw=len(raw),all_paths=len(paths))
    c.update("font_"+("unique_exact" if f.method=="EXACT_NAME" else "unique_subset") if len(f.resource_ids)==1 else "font_ambiguous" if f.resource_ids else "font_unmatched" for f in fonts)
    c.update("raw_link_"+l.status for l in links)
    c.update("unicode_"+l.unicode_relation for l in links if l.status=="MUTUAL_UNIQUE")
    matched={l.raw_ids[0] for l in links if l.status=="MUTUAL_UNIQUE"}
    c["raw_not_mutually_linked"]=len(raw)-len(matched)
    c.update("path_"+p.status for p in paths)
    c["raw_synthetic"]=sum(q.synthetic is True for q in raw)
    c["raw_synthetic_unknown"]=sum(q.synthetic is None for q in raw)
    c["paths_without_geometry"]=sum(p.geometry is None for p in paths)
    require(len(trace)==c["trace_glyph_occurrences"]==len(fonts)==len(links),"Trace roster drift")
    require(len(paths)==c["drawing_occurrences"],"Path roster drift")
    require(len(matched)==c["raw_link_MUTUAL_UNIQUE"],"One-to-one drift")
    require(len({t.id for t in trace})==len(trace) and len({q.id for q in raw})==len(raw),"Duplicate observation")
    require(all(set(f.resource_ids)<={x.ref.local_id for x in old.page.fonts} for f in fonts),"Font resource link drift")
    return EvidenceBundle(old.page,tuple(trace),tuple(raw),tuple(fonts),links,paths,tuple(sorted(c.items())))
