"""Native glyph geometry hypotheses. Not a semantic parser or accepted AST."""
from math import isfinite
from statistics import median
from collections import Counter
from document.native_geometry import bounding_union,valid_bbox
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

def height(g):
    return g.bbox[3]-g.bbox[1]

def center_y(b):
    return (b[1]+b[3])/2

def overlap_x(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))

def partition(gs,c):
    # Compare against an existing run's median baseline and height, not a
    # transitive adjacency chain. Preserve all significant glyphs.
    runs=[]
    for g in sorted(gs,key=lambda g:(g.origin[1],g.bbox[0],g.ref)):
        eligible=[]
        for i,r in enumerate(runs):
            h=median(height(x) for x in r)
            y=median(x.origin[1] for x in r)
            if abs(g.origin[1]-y)<=c["baseline_tolerance"]*min(h,height(g)) and min(h,height(g))/max(h,height(g))>=c["script_size_ratio"]:
                eligible.append((abs(g.origin[1]-y),i))
        if eligible:
            runs[min(eligible)[1]].append(g)
        else:
            runs.append([g])
    return [sorted(r,key=lambda g:(g.bbox[0],g.origin[0],g.ref)) for r in runs]


def build_structure(candidate,glyph_map,c):
    refs=[tuple(r) for r in candidate["glyph_refs"]]
    require(len(refs)==len(set(refs)) and set(refs)<=glyph_map.keys(),"Invalid candidate glyph roster")
    gs=[glyph_map[r] for r in refs]
    require(all(g.ref==r and valid_bbox(g.bbox) and len(g.origin)==2 and all(map(isfinite,g.origin)) for r,g in zip(refs,gs,strict=True)),"Invalid native glyph geometry")
    significant=[g for g in gs if g.role!="space"]
    spaces=sorted(g.ref for g in gs if g.role=="space")
    runs=[]
    by_run={}
    for i,rg in enumerate(partition(significant,c)):
        rid=f"r{i}"
        by_run[rid]=rg
        runs.append({"id":rid,"glyph_refs":[g.ref for g in rg],"bbox":bounding_union([g.bbox for g in rg]),
                     "baseline":median(g.origin[1] for g in rg),"height":median(height(g) for g in rg),
                     "roles":dict(sorted(Counter(g.role for g in rg).items()))})
    hypotheses=[]
    def emit(kind,subject,alternatives,status):
        require(bool(alternatives),"Empty structural hypothesis")
        body={"kind":kind,"subject":subject,"alternatives":alternatives,"status":status}
        hypotheses.append({"id":digest(canonical([candidate["candidate_id"],body])),**body})
    # Small displaced runs may attach to one or more actual native glyphs.
    for s in runs:
        if not set(s["roles"])&{"symbol","digit","operator","bar"}:
            continue
        # Do not treat dedicated horizontal bars as scripts.
        if set(s["roles"])=={"bar"}:
            continue
        sb=s["bbox"]
        opts=[]
        for r in runs:
            if s is r or s["height"]>c["script_size_ratio"]*r["height"]:
                continue
            h=r["height"]
            dy=s["baseline"]-r["baseline"]
            if not c["script_min_shift"]*h<=abs(dy)<=c["script_max_shift"]*h:
                continue
            for g in by_run[r["id"]]:
                if g.role not in {"symbol","digit","close","operator"}:
                    continue
                gap=sb[0]-g.bbox[2]
                if -.4*h<=gap<=c["script_max_gap"]*h and sb[0]>=g.bbox[0]:
                    opts.append({"kind":"SUPERSCRIPT" if dy<0 else "SUBSCRIPT","base_run":r["id"],
                                 "base_glyph_ref":g.ref,"script_run":s["id"],"baseline_delta":dy,"horizontal_gap":gap})
        if opts:
            emit("SCRIPT",s["id"],opts,"HYPOTHESIS" if len(opts)==1 else "AMBIGUOUS")
    # Text glyph bars only; vector/raster bars are outside this contract.
    for g in significant:
        b=g.bbox
        if g.role!="bar" or b[2]-b[0]<c["bar_aspect_min"]*height(g):
            continue
        above=[]
        below=[]
        for r in runs:
            if g.ref in r["glyph_refs"]:
                continue
            rb=r["bbox"]
            h=r["height"]
            w=rb[2]-rb[0]
            if overlap_x(rb,b)<c["fraction_x_overlap"]*min(w,b[2]-b[0]):
                continue
            if rb[3]<=b[3] and center_y(rb)<center_y(b) and max(0,b[1]-rb[3])<=c["fraction_side_gap"]*h:
                above.append(r["id"])
            if rb[1]>=b[1] and center_y(rb)>center_y(b) and max(0,rb[1]-b[3])<=c["fraction_side_gap"]*h:
                below.append(r["id"])
        if above and below:
            opts=[{"bar_ref":g.ref,"numerator_run":a,"denominator_run":d} for a in above for d in below]
            emit("NATIVE_BAR_FRACTION",g.ref,opts,"HYPOTHESIS" if len(opts)==1 else "AMBIGUOUS")
    # Role-only delimiters: ordered nesting does not establish shape compatibility.
    unresolved_delimiters=[]
    for r in runs:
        stack=[]
        for g in by_run[r["id"]]:
            if g.role=="open":
                stack.append(g)
            elif g.role=="close":
                if stack:
                    a=stack.pop()
                    emit("DELIMITER_ORDER",r["id"],[{"open_ref":a.ref,"close_ref":g.ref,"run":r["id"]}],"TYPE_UNVERIFIED")
                else:
                    unresolved_delimiters.append(g.ref)
        unresolved_delimiters.extend(g.ref for g in stack)
    accounted=[tuple(g) for r in runs for g in r["glyph_refs"]]+[tuple(g) for g in spaces]
    require(len(accounted)==len(set(accounted))==len(refs) and set(accounted)==set(refs),"Glyph partition drift")
    require(len({r["id"] for r in hypotheses})==len(hypotheses),"Duplicate hypothesis identity")
    return {"candidate_id":candidate["candidate_id"],"bbox_1000":candidate["bbox_1000"],
            "source_glyph_sha256":digest(canonical(sorted(refs))),"source_glyph_count":len(refs),
            "runs":runs,"space_refs":spaces,"hypotheses":hypotheses,
            "unpaired_delimiter_refs":sorted(unresolved_delimiters),
            "structure_status":"HYPOTHESES_ONLY" if hypotheses else "NO_TYPED_RELATION",
            "semantic_ast":"NOT_EVALUATED","source_text_export":False}


def validate_structure(record,candidate,glyph_map,c):
    # Deterministic exact replay checks geometry, role inventory, partition and
    # all relation endpoints; record cannot silently lose native glyphs.
    require(canonical(record)==canonical(build_structure(candidate,glyph_map,c)),"Structure replay mismatch")
