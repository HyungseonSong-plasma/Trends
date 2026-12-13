"""Adapter bridge from MuPDF observations into engine-neutral graph input."""
from math import isfinite
from math_engine.observation_graph import Observation,GraphInput
from math_engine.source import valid_box

def rule(p,width,c):
    g=p.geometry
    if not g or p.status=="INVALID_BOUNDS":
        return None
    x0,y0,x1,y1=p.rect
    w=x1-x0
    if not 2<=w<=c["bar_max_width_fraction"]*width:
        return None
    if len(g)==5 and g[0]==1 and p.paint_type in ("s","fs") and p.stroke_opacity is not None and p.stroke_opacity>0 and p.width is not None and p.width>0 and p.dashes in (None,"[] 0"):
        _,a,b,z,d=g
        thick=max(abs(b-d),p.width)
        if abs(b-d)<=.05 and thick<=c["bar_max_thickness"] and w>=c["bar_min_aspect"]*thick:
            return (b+d)/2
    if len(g)==6 and g[0]==3 and p.paint_type in ("f","fs") and p.fill_opacity is not None and p.fill_opacity>0:
        thick=y1-y0
        if 0<thick<=c["bar_max_thickness"] and w>=c["bar_min_aspect"]*thick:
            return (y0+y1)/2
    return None

def bridge(bundle,c):
    obs=[]
    for t in bundle.trace:
        active=bool(t.text and t.text.strip() and t.paint_type!=3 and valid_box(t.bbox) and len(t.origin)==2 and all(isfinite(x) for x in t.origin) and t.size is not None and isfinite(t.size) and t.size>0)
        obs.append(Observation("T:"+t.id,"TRACE",t.bbox,t.origin,t.text,t.size,active))
    for t in bundle.raw:
        obs.append(Observation("R:"+t.id,"RAW",t.bbox,t.origin,t.text,t.size))
    for p in bundle.paths:
        y=rule(p,bundle.page.frame.width,c)
        obs.append(Observation("P:"+p.id,"PATH",p.rect,active=y is not None,rule_y=y))
    for p in bundle.page.paints:
        if p.ref.kind=="image":
            obs.append(Observation("I:"+p.ref.local_id,"IMAGE",p.bbox))
    links=tuple(("T:"+l.trace_id,tuple("R:"+r for r in l.raw_ids),l.status,l.unicode_relation) for l in bundle.raw_links)
    inp=GraphInput(bundle.id,bundle.page.frame.width,bundle.page.frame.height,tuple(obs),links)
    inp.validate()
    return inp
