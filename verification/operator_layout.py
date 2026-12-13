"""Exact native operator identity and bounded geometric relation evidence."""
from statistics import median
from collections import Counter
from document.native_geometry import valid_bbox,bounding_union
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from verification.native_structure_graph import build_structure
from verification.algorithm_search.math_structure import features

def family(kind):
    if kind.endswith("INTEGRAL"):
        return "INTEGRAL"
    if kind.endswith("ROOT"):
        return "ROOT"
    return kind

def identity(text,operators):
    return operators.get(text) if isinstance(text,str) and len(text)==1 else None

def center(b):
    return ((b[0]+b[2])/2,(b[1]+b[3])/2)

def height(g):
    return g.bbox[3]-g.bbox[1]

def fragments(gs,gap):
    out=[]
    right=None
    for g in sorted(gs,key=lambda x:(x.bbox[0],x.ref)):
        if right is None or g.bbox[0]-right>gap:
            out.append([])
            right=g.bbox[2]
        out[-1].append(g)
        right=max(right,g.bbox[2])
    return out

def record_group(gs,run):
    return {"run_id":run,"glyph_refs":[g.ref for g in gs],"bbox":bounding_union([g.bbox for g in gs])}

def limit_options(op,graph,gm,operators,c):
    x,y=center(op.bbox)
    h=height(op)
    sides={"upper":[],"lower":[]}
    for run in graph["runs"]:
        # Limit hypotheses use only candidate members and small local glyphs.
        eligible=[]
        for ref in run["glyph_refs"]:
            g=gm[tuple(ref)]
            gx,gy=center(g.bbox)
            if g.ref==op.ref or identity(g.text,operators) or not g.text.strip():
                continue
            if height(g)<=c["limit_size_ratio"]*h and op.bbox[0]-c["limit_x_margin"]*h<=gx<=op.bbox[2]+c["limit_x_margin"]*h and c["limit_min_shift"]*h<=abs(gy-y)<=c["limit_max_shift"]*h:
                eligible.append(g)
        for side in sides:
            members=[g for g in eligible if (center(g.bbox)[1]<y if side=="upper" else center(g.bbox)[1]>y)]
            if not members:
                continue
            for part in fragments(members,c["limit_gap_height"]*median(height(g) for g in members)):
                sides[side].append(record_group(part,run["id"]))
    return {side:{"status":"NO_EVIDENCE" if not gs else "HYPOTHESIS" if len(gs)==1 else "AMBIGUOUS","options":gs} for side,gs in sides.items()}

def root_neighbor(op,graph,gm,c):
    # Only the contiguous prefix on the same native line, not a radicand claim.
    x,y=center(op.bbox)
    h=height(op)
    gs=sorted((g for g in gm.values() if g.ref[:2]==op.ref[:2] and g.ref!=op.ref and g.text.strip() and center(g.bbox)[0]>x),key=lambda g:(g.bbox[0],g.ref))
    chosen=[]
    right=op.bbox[2]
    for g in gs:
        if g.bbox[0]-right>c["right_gap_height"]*h or abs(center(g.bbox)[1]-y)>.65*h:
            break
        chosen.append(g)
        right=max(right,g.bbox[2])
    return {"status":"NEIGHBOR_EVIDENCE_ONLY" if chosen else "NO_EVIDENCE",
            "glyph_refs":[g.ref for g in chosen],"radicand_extent":"NOT_EVALUATED"}

def analyze(graph,glyphs,operators,c):
    refs=[tuple(r) for run in graph["runs"] for r in run["glyph_refs"]]+[tuple(r) for r in graph["space_refs"]]
    require(len(refs)==len(set(refs)) and set(refs)<=glyphs.keys(),"Candidate glyph roster drift")
    require(digest(canonical(sorted(refs)))==graph["source_glyph_sha256"],"Candidate glyph digest drift")
    gm={r:glyphs[r] for r in refs}
    out=[]
    for ref in sorted(gm):
        op=gm[ref]
        kind=identity(op.text,operators)
        if not kind:
            continue
        require(valid_bbox(op.bbox),"Invalid operator geometry")
        body={"operator_ref":ref,"operator_kind":kind,"family":family(kind),"bbox":op.bbox,
              "operand_scope":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED"}
        if family(kind)=="ROOT":
            body["right_neighbor"]=root_neighbor(op,graph,gm,c)
        else:
            body["limits"]=limit_options(op,graph,gm,operators,c)
        out.append({"id":digest(canonical([graph["candidate_id"],body])),**body})
    require(len({r["operator_ref"] for r in out})==len(out),"Duplicate operator ref")
    return {"candidate_id":graph["candidate_id"],"source_graph_sha256":digest(canonical(graph)),
            "source_glyph_count":len(refs),"operators":out,"semantic_ast":"NOT_EVALUATED"}

def window(op,glyphs,page_id,w,h,operators,c,structure_c):
    x,y=center(op.bbox)
    H=height(op)
    box=(x-c["window_x_height"]*H,y-c["window_y_height"]*H,x+c["window_x_height"]*H,y+c["window_y_height"]*H)
    gs=[g for g in glyphs.values() if box[0]<=center(g.bbox)[0]<=box[2] and box[1]<=center(g.bbox)[1]<=box[3]]
    require(any(g.ref==op.ref for g in gs),"Operator excluded from local window")
    b=bounding_union([g.bbox for g in gs])
    q={"candidate_id":digest(canonical(["OPERATOR_SOURCE_WINDOW",page_id,op.ref])),
       "bbox_1000":[1000*b[0]/w,1000*b[1]/h,1000*b[2]/w,1000*b[3]/h],"glyph_refs":sorted(g.ref for g in gs)}
    graph=build_structure(q,{g.ref:g for g in features(gs)},structure_c)
    result=analyze(graph,glyphs,operators,c)
    require(any(r["operator_ref"]==op.ref for r in result["operators"]),"Missing window anchor")
    return {"anchor_ref":op.ref,"window_kind":"SOURCE_ONLY_NOT_DETECTOR_CANDIDATE","graph":graph,"analysis":result}
