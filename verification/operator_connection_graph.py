"""Typed native connection graph and operator failure attribution."""
import unicodedata
from collections import defaultdict
from verification.operator_layout import center,height,identity
from verification.operator_scope import integral_groups,root_groups
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

def differential_marker(text):
    return text=="d" or (len(text)==1 and 0x1D400<=ord(text)<=0x1D7FF and unicodedata.normalize("NFKC",text)=="d")

def alphabetic(text):
    return len(text)==1 and text.isalpha()

def native_next(gs):
    lines=defaultdict(list)
    for g in gs:
        if g.text.strip():
            lines[g.ref[:2]].append(g)
    out={}
    for line in lines.values():
        seq=sorted(line,key=lambda g:g.ref)
        out.update((a.ref,z.ref) for a,z in zip(seq,seq[1:]))
    return out

def horizontal(gs,c):
    out=[]
    for a in gs:
        if not a.text.strip():
            continue
        h=height(a)
        x,y=center(a.bbox)
        choices=[]
        for z in gs:
            if z.ref==a.ref or not z.text.strip():
                continue
            X,Y=center(z.bbox)
            H=min(h,height(z))
            gap=z.bbox[0]-a.bbox[2]
            if X>x and abs(Y-y)<=c["baseline_ratio"]*H and -.25*H<=gap<=c["gap_height"]*H:
                choices.append((max(0,gap)/H,z.ref))
        if choices:
            m=min(v for v,_ in choices)
            out.extend((a.ref,ref) for v,ref in choices if v<=m+c["tie_tolerance"])
    return sorted(out)

def differential_options(op,nexts,gm,right,operators):
    out=[]
    a=nexts.get(op.ref)
    z=nexts.get(a)
    after=nexts.get(z)
    if a and z and after and differential_marker(gm[a].text) and alphabetic(gm[z].text) and not identity(gm[z].text,operators):
        out.append({"kind":"PREFIX_DIFFERENTIAL_EVIDENCE","refs":[a,z],"following_ref":after})
    # Narrow normalization: construct a local proxy for the legacy suffix matcher.
    from dataclasses import replace
    gs=[replace(gm[r],text="d") if differential_marker(gm[r].text) else gm[r] for r in right]
    for q in integral_groups(gs,operators):
        out.append({"kind":"SUFFIX_DIFFERENTIAL_EVIDENCE","refs":q["differential_refs"],"preceding_refs":q["body_refs"]})
    return out

def root_diagnostic(op,right,gm,bars,c):
    h=height(op)
    _,y=center(op.bbox)
    candidates=[]
    for b in bars:
        if b["status"]!="BAR_HYPOTHESIS":
            continue
        x0,y0,x1,y1=b["bbox"]
        if abs(x0-op.bbox[2])<=c["overbar_join_height"]*h and y0<y and abs(y0-op.bbox[1])<=c["overbar_start_height"]*h:
            candidates.append(b)
    hits=root_groups(op,[gm[r] for r in right],candidates,c)
    return {"anchored_bar_ids":[b["id"] for b in candidates],"scope_bar_ids":[b["overbar_id"] for b in hits],
            "reason":"NO_RIGHT_RUN" if not right else "NO_ANCHORED_BAR" if not candidates else "BAR_COVERAGE_OR_CONTIGUITY" if not hits else "PRIOR_SCOPE_EVIDENCE"}

def build(record,glyphs,bars,operators,c,scope_c):
    win=record["window"]
    graph=win["graph"]
    refs=[tuple(r) for run in graph["runs"] for r in run["glyph_refs"]]+[tuple(r) for r in graph["space_refs"]]
    require(len(refs)==len(set(refs))==graph["source_glyph_count"] and set(refs)<=glyphs.keys(),"Window glyph roster drift")
    require(digest(canonical(sorted(refs)))==graph["source_glyph_sha256"],"Window glyph digest drift")
    gm={r:glyphs[r] for r in refs}
    gs=list(gm.values())
    nexts=native_next(gs)
    edges=[]
    def edge(kind,src,dst,provenance=None):
        require(src in gm and dst in gm and src!=dst,"Invalid graph edge")
        edges.append({"kind":kind,"source":src,"target":dst,"provenance":provenance})
    for a,z in sorted(nexts.items()):
        edge("NATIVE_SUCCESSOR",a,z)
    for a,z in horizontal(gs,c):
        edge("NEAREST_HORIZONTAL",a,z)
    runs={r["id"]:r["glyph_refs"] for r in graph["runs"]}
    for h in graph["hypotheses"]:
        if h["kind"]=="SCRIPT" and h["status"]=="HYPOTHESIS" and len(h["alternatives"])==1:
            a=h["alternatives"][0]
            for z in runs[a["script_run"]]:
                edge(a["kind"],tuple(a["base_glyph_ref"]),tuple(z),h["id"])
    prior={tuple(r["operator_ref"]):r for r in record["scope"]["operators"]}
    a=tuple(win["anchor_ref"])
    require(a in prior,"Missing anchor scope")
    out=[]
    for o in win["analysis"]["operators"]:
        k=tuple(o["operator_ref"])
        p=prior[k]
        excluded=set()
        for side,l in o.get("limits",{}).items():
            for i,opt in enumerate(l["options"]):
                for z in opt["glyph_refs"]:
                    z=tuple(z)
                    excluded.add(z)
                    edge("BOUND_"+side.upper(),k,z,[o["id"],i])
        for i,opt in enumerate(p["scope_options"]):
            for z in opt["scope_refs"]:
                edge("PRIOR_SCOPE",k,tuple(z),i)
        right=[tuple(r) for r in p["right_run_refs"]]
        op=gm[k]
        result={"operator_ref":k,"family":o["family"],"prior_status":p["status"],
                "prior_scope_sha256":digest(canonical(p))}
        if o["family"]=="INTEGRAL":
            opts=differential_options(op,nexts,gm,right,operators)
            result["differential_evidence"]=opts
            reason="DIFFERENTIAL_EVIDENCE" if opts else "NO_EXPLICIT_DIFFERENTIAL_EVIDENCE"
        elif o["family"] in ("SUM","PRODUCT"):
            z=nexts.get(k)
            while z in excluded:
                z=nexts.get(z)
            result["native_operand_neighbor"]=z
            reason="NATIVE_OPERAND_NEIGHBOR" if z else "NO_NATIVE_OPERAND_NEIGHBOR"
        else:
            d=root_diagnostic(op,right,gm,bars,scope_c)
            result["root_diagnostic"]=d
            reason=d["reason"]
        result["diagnosis"]=reason if p["status"]!="SCOPE_HYPOTHESIS" else "PRIOR_SCOPE_RETAINED"
        out.append(result)
    nodes=[{"ref":r,"bbox":gm[r].bbox} for r in sorted(refs)]
    unique={canonical(e):e for e in edges}
    edges=[{"id":digest(canonical([graph["candidate_id"],e])),**e} for _,e in sorted(unique.items())]
    require(len({e["id"] for e in edges})==len(edges),"Duplicate graph edge ID")
    return {"anchor_ref":a,"candidate_id":graph["candidate_id"],"source_graph_sha256":digest(canonical(graph)),
            "nodes":nodes,"edges":edges,"operators":out,"semantic_ast":"NOT_EVALUATED"}
