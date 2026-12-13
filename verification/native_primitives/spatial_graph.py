"""R1C-01 page-local spatial hypotheses over verified R1B inventory.

No semantic interpretation, ownership selection, or detector integration.
"""
from dataclasses import dataclass, asdict
from math import isfinite
import json

from verification.native_primitives.inventory import build, verify, hash_native
from document.native_geometry import valid_bbox


@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    refs: tuple
    bbox: tuple
    baseline: float | None = None
    size: float | None = None
    span_ref: tuple | None = None
    width: float | None = None


@dataclass(frozen=True)
class Edge:
    kind: str
    source: str
    target: str
    evidence: tuple


@dataclass(frozen=True)
class Graph:
    version: str
    inventory_sha256: str
    detail_sha256: str
    vector_sha256: str
    page_size: tuple
    nodes: tuple
    edges: tuple
    unsupported_vector_items: int


def point(value):
    if not isinstance(value,dict) or value.get("native_type")!="Point":
        return None
    v=value.get("values")
    if not isinstance(v,list) or len(v)!=2 or not all(isinstance(x,(int,float)) and isfinite(x) for x in v):
        return None
    return tuple(v)


def make_nodes(inv,w,h):
    spans={s.ref:s for s in inv.spans}
    nodes=[]
    for i,run in enumerate(inv.runs):
        size=spans[run.span_ref].size
        if not valid_bbox(run.bbox) or not size or size<=0:
            raise ValueError("Invalid verified run")
        nodes.append(Node(f"r:{i}","SYMBOL_RUN",run.refs,run.bbox,
                          run.baseline,size,run.span_ref))
    unsupported=0
    for path in inv.vectors:
        raw=json.loads(path.source)
        width=raw.get("width")
        stroked=raw.get("type") in ("s","fs") and isinstance(width,(int,float)) and isfinite(width) and width>0
        for i,item in enumerate(raw["items"]):
            if not stroked or len(item)!=3 or item[0]!="l":
                unsupported+=1
                continue
            a,b=point(item[1]),point(item[2])
            if a is None or b is None or a[1]!=b[1] or a[0]==b[0]:
                unsupported+=1
                continue
            left,right=sorted((a[0],b[0]))
            y=a[1]
            if not (0<=left<right<=w and 0<=y<=h):
                unsupported+=1
                continue
            nodes.append(Node(f"s:{path.index}:{i}","HORIZONTAL_STROKE",
                              ((path.index,i),),(left,y,right,y),width=width))
    return tuple(nodes),unsupported


def run_edges(a,b):
    """Directed geometry; multiple alternative parents may share a target."""
    if b.bbox[0]<=a.bbox[0]:
        return ()
    gap=b.bbox[0]-a.bbox[2]
    delta=b.baseline-a.baseline
    size=max(a.size,b.size)
    result=[]
    def edge(kind,scale):
        result.append(Edge(kind,a.id,b.id,(("gap_over_size",gap/scale),
                     ("baseline_delta_over_size",delta/scale),
                     ("target_size_over_source",b.size/a.size))))
    if -.25*size<=gap<=1.5*size and abs(delta)<=.25*size:
        edge("RIGHT_NEAR",size)
    if b.size<=.8*a.size and -.25*a.size<=gap<=a.size:
        if -a.size<=delta<=-.2*a.size:
            edge("SUPERSCRIPT_HYPOTHESIS",a.size)
        if .2*a.size<=delta<=a.size:
            edge("SUBSCRIPT_HYPOTHESIS",a.size)
    return tuple(result)


def stroke_edges(run,stroke):
    x0,y0,x1,y1=run.bbox
    l,y,r,_=stroke.bbox
    overlap=max(0,min(x1,r)-max(x0,l))
    coverage=overlap/(x1-x0)
    if coverage<.5:
        return ()
    mid=(y0+y1)/2
    if mid<y and 0<=y-y1<=run.size:
        kind,gap="ABOVE_STROKE",y-y1
    elif mid>y and 0<=y0-y<=run.size:
        kind,gap="BELOW_STROKE",y0-y
    else:
        return ()
    return (Edge(kind,run.id,stroke.id,(("horizontal_overlap_fraction",coverage),
                   ("vertical_gap_over_size",gap/run.size))),)


def from_inventory(inv,w,h):
    nodes,unsupported=make_nodes(inv,w,h)
    runs=tuple(n for n in nodes if n.kind=="SYMBOL_RUN")
    strokes=tuple(n for n in nodes if n.kind=="HORIZONTAL_STROKE")
    edges=[]
    for a in runs:
        for b in runs:
            if a.id!=b.id:
                edges.extend(run_edges(a,b))
        for s in strokes:
            edges.extend(stroke_edges(a,s))
    return Graph("R1C-01",hash_native(asdict(inv)),inv.detail_sha256,inv.vector_sha256,
                 (w,h),nodes,tuple(sorted(edges,key=lambda e:(e.kind,e.source,e.target))),
                 unsupported)


def build_verified(detail,drawings,w,h):
    if not all(isinstance(v,(int,float)) and isfinite(v) and v>0 for v in (w,h)):
        raise ValueError("Invalid page frame")
    inv=build(detail,drawings,w,h)
    verify(inv,detail,drawings,w,h)
    return from_inventory(inv,w,h)


def verify_graph(graph,detail,drawings,w,h):
    """Exact reconstruction binds every node and edge to the same snapshot."""
    if graph!=build_verified(detail,drawings,w,h):
        raise ValueError("Spatial graph source or relation drift")
    return True
