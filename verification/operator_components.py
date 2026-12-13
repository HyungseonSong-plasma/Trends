"""Source-owned operator components; incomplete fragments are not operands."""
from verification.operator_connection_graph import native_next,differential_marker,alphabetic
from verification.operator_scope import PAIRS,CLOSERS,RELATIONS
from verification.operator_layout import identity
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

def rs(items):
    return {tuple(x) for x in items}

def trace(start,full,gm,window,operators):
    stack=[]
    seq=[]
    first_group=gm[start].text in PAIRS
    k=start
    while k is not None:
        if k not in window:
            return seq,"WINDOW_OMISSION"
        t=gm[k].text
        if t in RELATIONS or (not stack and t in (",",";")):
            return seq,"EXPLICIT_SEPARATOR"
        if identity(t,operators):
            return seq,"NEXT_LARGE_OPERATOR"
        if t in PAIRS:
            stack.append(PAIRS[t])
        elif t in CLOSERS:
            if not stack or stack[-1]!=t:
                return seq,"UNMATCHED_DELIMITER"
            stack.pop()
        seq.append(k)
        if first_group and not stack:
            return seq,"BALANCED_INITIAL_GROUP"
        k=full.get(k)
    return seq,"UNFINISHED_GROUP" if stack else "NATIVE_LINE_END"

def prefix_verified(op,e,full,gm,window):
    a,z=map(tuple,e["refs"])
    after=tuple(e["following_ref"])
    return {a,z,after}<=window and full.get(op)==a and full.get(a)==z and full.get(z)==after and differential_marker(gm[a].text) and alphabetic(gm[z].text)

def start_options(anchor,full,window,excluded,edges):
    native=full.get(anchor)
    while native in excluded and native in window:
        native=full.get(native)
    # An omitted native successor is not permission to bridge a source gap.
    if native is not None and native not in window:
        return [],"NATIVE_SUCCESSOR_OUTSIDE_WINDOW"
    if native is not None:
        return [{"ref":native,"evidence":"FULL_NATIVE_SUCCESSOR"}],"NATIVE"
    near=sorted({tuple(e["target"]) for e in edges if e["kind"]=="NEAREST_HORIZONTAL" and tuple(e["source"])==anchor and tuple(e["target"]) in window-excluded})
    return [{"ref":z,"evidence":"NEAREST_HORIZONTAL"} for z in near],"HORIZONTAL" if near else "NO_SUCCESSOR"

def overlap_kind(a,b):
    if a==b:
        return "EQUAL"
    if a<b:
        return "STRICT_SUBSET"
    if b<a:
        return "STRICT_SUPERSET"
    return "PARTIAL_OVERLAP" if a&b else "DISJOINT"

def build(connection,record,glyphs,operators):
    win=record["window"]
    graph=win["graph"]
    require(connection["source_graph_sha256"]==digest(canonical(graph)) and connection["candidate_id"]==graph["candidate_id"],"Connection graph link drift")
    window=rs(n["ref"] for n in connection["nodes"])
    require(window<=glyphs.keys() and len(window)==graph["source_glyph_count"],"Glyph roster drift")
    require(digest(canonical(sorted(window)))==graph["source_glyph_sha256"],"Glyph digest drift")
    full=native_next(glyphs.values())
    edges=connection["edges"]
    require(all(tuple(e["source"]) in window and tuple(e["target"]) in window for e in edges),"Connection endpoint drift")
    missing_native=[e["id"] for e in edges if e["kind"]=="NATIVE_SUCCESSOR" and full.get(tuple(e["source"]))!=tuple(e["target"])]
    prior={tuple(r["operator_ref"]):r for r in record["scope"]["operators"]}
    original={tuple(r["operator_ref"]):r for r in win["analysis"]["operators"]}
    rows=[]
    for o in connection["operators"]:
        k=tuple(o["operator_ref"])
        p=prior[k]
        require(o["prior_scope_sha256"]==digest(canonical(p)),"Prior scope link drift")
        excluded=rs(g for a in original[k].get("limits",{}).values() for opt in a["options"] for g in opt["glyph_refs"])
        row={"operator_ref":k,"family":o["family"],"prior_status":p["status"],"prior_scope_sha256":o["prior_scope_sha256"],
             "differential_components":[],"operand_fragments":[],"scope_status":"UNRESOLVED"}
        if o["family"]=="ROOT":
            row["scope_status"]="PRIOR_SCOPE_RETAINED" if p["status"]=="SCOPE_HYPOTHESIS" else "ROOT_UNRESOLVED"
        else:
            if o["family"]=="INTEGRAL":
                for e in o.get("differential_evidence",[]):
                    if e["kind"]=="PREFIX_DIFFERENTIAL_EVIDENCE":
                        verified=prefix_verified(k,e,full,glyphs,window)
                        row["differential_components"].append({**e,"status":"FULL_NATIVE_ADJACENCY" if verified else "ADJACENCY_UNVERIFIED"})
                    else:
                        row["differential_components"].append({**e,"status":"PRIOR_SUFFIX_EVIDENCE"})
                verified=[e for e in row["differential_components"] if e["status"]=="FULL_NATIVE_ADJACENCY"]
                starts=[{"ref":tuple(e["following_ref"]),"evidence":"AFTER_PREFIX_DIFFERENTIAL"} for e in verified]
                route="PREFIX_DIFFERENTIAL" if starts else "NO_VERIFIED_PREFIX"
            else:
                starts,route=start_options(k,full,window,excluded,edges)
            row["start_route"]=route
            row["start_options"]=starts
            for start in starts:
                seq,reason=trace(tuple(start["ref"]),full,glyphs,window,operators)
                require(set(seq)<=window and len(seq)==len(set(seq)),"Fragment roster drift")
                row["operand_fragments"].append({"start":start,"glyph_refs":seq,"stop_reason":reason})
            if len(starts)>1:
                row["scope_status"]="AMBIGUOUS_START"
            elif len(starts)==1 and row["operand_fragments"][0]["glyph_refs"]:
                row["scope_status"]="EXPLICIT_GROUP_HYPOTHESIS" if row["operand_fragments"][0]["stop_reason"]=="BALANCED_INITIAL_GROUP" else "BOUNDED_FRAGMENT_ONLY"
            elif row["differential_components"]:
                row["scope_status"]="DIFFERENTIAL_EVIDENCE_ONLY"
        rows.append(row)
    root_scopes=[]
    for k,p in prior.items():
        if original[k]["family"]=="ROOT":
            for i,o in enumerate(p["scope_options"]):
                root_scopes.append((k,i,rs(o["scope_refs"])|{k}))
    relations=[]
    for i,(a,ai,x) in enumerate(root_scopes):
        for b,bi,y in root_scopes[i+1:]:
            if a!=b and x&y:
                relations.append({"left_ref":a,"left_option":ai,"right_ref":b,"right_option":bi,"membership_relation":overlap_kind(x,y),"nesting":"NOT_EVALUATED"})
    require(all(tuple(r["operator_ref"]) in window for r in rows),"Operator outside window")
    return {"anchor_ref":connection["anchor_ref"],"candidate_id":connection["candidate_id"],
            "source_connection_sha256":digest(canonical(connection)),"source_glyph_refs":sorted(window),
            "omitted_native_edge_ids":sorted(missing_native),"operators":rows,"root_overlap_evidence":relations,
            "semantic_ast":"NOT_EVALUATED"}
