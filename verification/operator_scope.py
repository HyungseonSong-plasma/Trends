"""Bounded operator scope hypotheses; source geometry is not semantic truth."""
from collections import Counter
from statistics import median
from verification.operator_layout import center,height,identity
from verification.fraction_hierarchy import refset,script_edges,layout,leaves
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PAIRS={"(":")","[":"]","{":"}","⟨":"⟩"}
CLOSERS=set(PAIRS.values())
RELATIONS=set("=≤≥≠≈≡")

def right_run(op,gm,excluded,c):
    h=height(op)
    x,y=center(op.bbox)
    pool=sorted((g for g in gm.values() if g.ref!=op.ref and g.ref not in excluded and g.text.strip() and center(g.bbox)[0]>x and abs(center(g.bbox)[1]-y)<=c["baseline_ratio"]*h),key=lambda g:(g.bbox[0],g.ref))
    out=[]
    right=op.bbox[2]
    for g in pool:
        if g.bbox[0]-right>c["max_gap_height"]*h:
            break
        out.append(g)
        right=max(right,g.bbox[2])
    return out

def delimiter_group(gs):
    if not gs or gs[0].text not in PAIRS:
        return []
    stack=[]
    for i,g in enumerate(gs):
        t=g.text
        if t in PAIRS:
            stack.append(PAIRS[t])
        elif t in CLOSERS:
            if not stack or stack.pop()!=t:
                return []
            if not stack:
                return [gs[:i+1]] if i>=2 else []
    return []

def integral_groups(gs,operators):
    stack=[]
    out=[]
    for i,g in enumerate(gs):
        t=g.text
        if t in RELATIONS or identity(t,operators):
            break
        if t in PAIRS:
            stack.append(PAIRS[t])
        elif t in CLOSERS:
            if not stack or stack.pop()!=t:
                break
        if not stack and t=="d" and i>0 and i+1<len(gs):
            v=gs[i+1]
            if len(v.text)==1 and v.text.isalpha() and not identity(v.text,operators):
                out.append({"body_refs":[x.ref for x in gs[:i]],"differential_refs":[g.ref,v.ref],
                            "scope_refs":[x.ref for x in gs[:i+2]]})
    return out

def root_groups(op,gs,bars,c):
    h=height(op)
    x,y=center(op.bbox)
    out=[]
    for b in bars:
        if b["status"]!="BAR_HYPOTHESIS":
            continue
        x0,y0,x1,y1=b["bbox"]
        if not (abs(x0-op.bbox[2])<=c["overbar_join_height"]*h and y0<y and abs(y0-op.bbox[1])<=c["overbar_start_height"]*h):
            continue
        chosen=[]
        right=x0
        for g in gs:
            gx,gy=center(g.bbox)
            if gx>x1:
                break
            if gx<x0 or gy<=y1 or g.bbox[0]-right>c["overbar_max_gap_height"]*h:
                chosen=[]
                break
            chosen.append(g)
            right=max(right,g.bbox[2])
        if not chosen:
            continue
        width=x1-x0
        cover=max(0,min(x1,max(g.bbox[2] for g in chosen))-max(x0,min(g.bbox[0] for g in chosen)))/width
        if cover>=c["overbar_min_cover"]:
            out.append({"scope_refs":[g.ref for g in chosen],"overbar_id":b["id"],"coverage":cover})
    return out

def analyze_scope(window,glyphs,bars,operators,c):
    graph=window["graph"]
    refs=refset([r for run in graph["runs"] for r in run["glyph_refs"]]+graph["space_refs"])
    require(refs<=glyphs.keys() and len(refs)==graph["source_glyph_count"],"Scope glyph roster drift")
    gm={r:glyphs[r] for r in refs}
    results=[]
    for prior in window["analysis"]["operators"]:
        op=gm[tuple(prior["operator_ref"])]
        require(identity(op.text,operators)==prior["operator_kind"],"Operator identity drift")
        excluded=set()
        bounds={}
        ambiguous=False
        for side,record in prior.get("limits",{}).items():
            options=record["options"]
            for a in options:
                excluded.update(refset(a["glyph_refs"]))
            if len(options)==1:
                bounds[side]=refset(options[0]["glyph_refs"])
            elif len(options)>1:
                ambiguous=True
        gs=right_run(op,gm,excluded,c)
        f=prior["family"]
        if f=="ROOT":
            opts=root_groups(op,gs,bars,c)
        elif f=="INTEGRAL":
            opts=integral_groups(gs,operators)
        else:
            opts=[{"scope_refs":[g.ref for g in group]} for group in delimiter_group(gs)]
        rec={"operator_ref":op.ref,"operator_kind":prior["operator_kind"],"family":f,
             "prior_operator_sha256":digest(canonical(prior)),"right_run_refs":[g.ref for g in gs],
             "scope_options":opts,"status":"NO_SCOPE_EVIDENCE" if not opts else "AMBIGUOUS_SCOPE" if len(opts)>1 else "SCOPE_HYPOTHESIS",
             "layout":None}
        if len(opts)==1:
            scope=refset(opts[0]["scope_refs"])
            groups=[{op.ref},scope,*bounds.values()]
            if ambiguous:
                rec["status"]="AMBIGUOUS_BOUNDS"
            elif sum(map(len,groups))!=len(set().union(*groups)):
                rec["status"]="OWNERSHIP_CONFLICT"
            else:
                edges=script_edges(graph)
                sl=layout(scope,edges,gm)
                bl={k:layout(v,edges,gm) for k,v in bounds.items()}
                if sl is None or any(v is None for v in bl.values()):
                    rec["status"]="OWNERSHIP_CONFLICT"
                else:
                    require(set(leaves(sl))==scope and all(set(leaves(bl[k]))==v for k,v in bounds.items()),"Layout leaf drift")
                    rec["layout"]={"kind":"OPERATOR_LAYOUT_HYPOTHESIS","operator_ref":op.ref,"scope":sl,"bounds":bl}
        results.append(rec)
    # Shared operator/operand ownership across proposed layouts is unresolved, not
    # silently converted into a nested expression.
    owned={}
    for i,r in enumerate(results):
        l=r["layout"]
        if l:
            owned[i]={tuple(l["operator_ref"]),*leaves(l["scope"]),*(g for b in l["bounds"].values() for g in leaves(b))}
    conflict={i for i,a in owned.items() for j,b in owned.items() if i!=j and a&b}
    for i in conflict:
        results[i].update(status="CROSS_OPERATOR_OWNERSHIP_CONFLICT",layout=None)
    used=set().union(*(a for i,a in owned.items() if i not in conflict))
    require(used<=refs,"Invented glyph")
    return {"anchor_ref":window["anchor_ref"],"candidate_id":graph["candidate_id"],
            "source_graph_sha256":digest(canonical(graph)),"operators":results,
            "source_glyph_count":len(refs),"unassigned_glyph_refs":sorted(refs-used),"semantic_ast":"NOT_EVALUATED"}
