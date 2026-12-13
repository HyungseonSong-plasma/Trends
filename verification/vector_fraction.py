"""Experimental MuPDF drawing adapter and source-only fraction hypotheses."""
from math import isfinite
from statistics import median
from collections import Counter
from document.native_geometry import bounding_union,valid_bbox
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from verification.native_structure_graph import height,center_y,overlap_x

def finite(xs):
    return all(isfinite(x) for x in xs)

def segments(item):
    kind=item[0]
    if kind=="l":
        return [(tuple(item[1]),tuple(item[2]))]
    if kind=="re":
        x,y,X,Y=tuple(item[1])
        return [((x,y),(X,y)),((X,y),(X,Y)),((X,Y),(x,Y)),((x,Y),(x,y))]
    return []


def verticals(paths,c):
    result=[]
    for i,path in enumerate(paths):
        for j,item in enumerate(path["items"]):
            for a,b in segments(item):
                if finite((*a,*b)) and abs(a[0]-b[0])<=c["horizontal_tolerance"] and abs(a[1]-b[1])>c["max_thickness"]:
                    result.append((i,j,(a[0]+b[0])/2,min(a[1],b[1]),max(a[1],b[1])))
    return result


def drawing_inventory(paths,w,h,page_id,c):
    """Only simple painted path items. Geometry is not proof of effective visibility."""
    require(w>0 and h>0 and finite((w,h)),"Invalid page frame")
    vs=verticals(paths,c)
    counts=Counter()
    bars=[]
    for i,p in enumerate(paths):
        items=p["items"]
        if len(items)!=1:
            counts["MULTI_ITEM_PATH"]+=1
            continue
        item=items[0]
        kind=item[0]
        if kind=="l" and p.get("type") in ("s","fs") and (p.get("stroke_opacity") or 0)>0 and p.get("color") is not None:
            if p.get("dashes") not in (None,"","[] 0","[] 0.0"):
                counts["DASHED"]+=1
                continue
            a,b=tuple(item[1]),tuple(item[2])
            t=p.get("width")
            if t is None or not finite((*a,*b,t)) or t<=0 or abs(a[1]-b[1])>c["horizontal_tolerance"]:
                counts["NON_HORIZONTAL_OR_INVALID_STROKE"]+=1
                continue
            x,X=sorted((a[0],b[0]))
            y=(a[1]+b[1])/2
            box=(x,y-t/2,X,y+t/2)
            source="STROKE_SEGMENT"
        elif kind=="re" and p.get("type")=="f" and (p.get("fill_opacity") or 0)>0 and p.get("fill") is not None:
            box=tuple(item[1])
            t=box[3]-box[1]
            source="FILLED_RECTANGLE"
        else:
            counts["UNSUPPORTED_ITEM"]+=1
            continue
        if not valid_bbox(box) or not (0<=box[0]<box[2]<=w and 0<=box[1]<box[3]<=h):
            counts["INVALID_OR_OUTSIDE_FRAME"]+=1
            continue
        length=box[2]-box[0]
        if not c["min_width"]<=length<=c["max_width_page_fraction"]*w or not 0<t<=c["max_thickness"] or length/t<c["min_aspect"]:
            counts["SHAPE_LIMIT"]+=1
            continue
        y=center_y(box)
        tol=c["junction_tolerance"]
        junctions=[[a,b] for a,b,x,y0,y1 in vs if a!=i and box[0]-tol<=x<=box[2]+tol and y0-tol<=y<=y1+tol]
        status="JUNCTION_EXCLUDED" if junctions else "BAR_HYPOTHESIS"
        counts[status]+=1
        body={"page_id":page_id,"path_ordinal":i,"item_ordinal":0,"seqno":p.get("seqno"),"source":source,
              "bbox":box,"junctions":junctions,"status":status}
        bars.append({"id":digest(canonical(body)),**body})
    require(sum(counts.values())==len(paths),"Drawing inventory accounting drift")
    return {"paths":len(paths),"counts":dict(counts),"bars":bars}


def read_drawings(path,n,w,h,page_id,c):
    import pymupdf
    with pymupdf.open(path) as doc:
        require(doc.is_pdf and not doc.needs_pass and 1<=n<=len(doc),"Invalid PDF or page")
        p=doc[n-1]
        require(p.rotation==0 and tuple(p.rect)==(0,0,w,h),"Unsupported drawing frame")
        return drawing_inventory(p.get_drawings(),w,h,page_id,c)


def local_segments(run,glyphs,bar,c):
    h=run["height"]
    margin=c["x_margin_height"]*h
    gs=[glyphs[tuple(r)] for r in run["glyph_refs"]]
    gs=[g for g in gs if bar[0]-margin<=(g.bbox[0]+g.bbox[2])/2<=bar[2]+margin]
    groups=[]
    right=None
    for g in sorted(gs,key=lambda x:(x.bbox[0],x.ref)):
        if right is None or g.bbox[0]-right>c["run_gap_height"]*h:
            groups.append([])
            right=g.bbox[2]
        groups[-1].append(g)
        right=max(right,g.bbox[2])
    out=[]
    for group in groups:
        box=bounding_union([g.bbox for g in group])
        out.append({"run":run["id"],"glyph_refs":[g.ref for g in group],"bbox":box,
                    "height":median(height(g) for g in group)})
    return out


def associate(graph,glyphs,bars,w,h,c):
    q=graph["bbox_1000"]
    cb=(q[0]*w/1000,q[1]*h/1000,q[2]*w/1000,q[3]*h/1000)
    runs=graph["runs"]
    if not runs:
        return []
    margin=c["x_margin_height"]*median(r["height"] for r in runs)
    out=[]
    for bar in bars:
        if bar["status"]!="BAR_HYPOTHESIS":
            continue
        b=bar["bbox"]
        if not (cb[0]-margin<=b[0]<b[2]<=cb[2]+margin and cb[1]-margin<=b[1]<b[3]<=cb[3]+margin):
            continue
        above=[]
        below=[]
        for r in runs:
            for s in local_segments(r,glyphs,b,c):
                box=s["bbox"]
                H=s["height"]
                if b[3]-b[1]>c["max_bar_height_ratio"]*H:
                    continue
                if overlap_x(box,b)<c["side_overlap"]*min(box[2]-box[0],b[2]-b[0]):
                    continue
                if center_y(box)<center_y(b) and box[3]<=b[3]+c["side_cross_height"]*H and max(0,b[1]-box[3])<=c["side_gap_height"]*H:
                    above.append(s)
                if center_y(box)>center_y(b) and box[1]>=b[1]-c["side_cross_height"]*H and max(0,box[1]-b[3])<=c["side_gap_height"]*H:
                    below.append(s)
        opts=[{"numerator":a,"denominator":d} for a in above for d in below if a["run"]!=d["run"] and not set(a["glyph_refs"])&set(d["glyph_refs"])]
        if opts:
            body={"kind":"VECTOR_BAR_FRACTION","bar_id":bar["id"],"alternatives":opts,
                  "status":"HYPOTHESIS" if len(opts)==1 else "AMBIGUOUS"}
            out.append({"id":digest(canonical([graph["candidate_id"],body])),**body})
    require(len({r["id"] for r in out})==len(out),"Duplicate vector relation")
    return out
