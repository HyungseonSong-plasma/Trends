"""Evidence-backed layout forest; intentionally not a semantic expression tree."""
from collections import Counter
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require
from verification.fraction_hierarchy import leaves

def refs(xs):
    return {tuple(x) for x in xs}

def region(kind,slots,provenance,universe):
    s={k:refs(v) for k,v in slots.items()}
    require(s and all(s.values()),"Empty composition slot")
    m=set().union(*s.values())
    require(m<=universe and len(m)==sum(map(len,s.values())),"Invalid region membership")
    body={"kind":kind,"slots":{k:sorted(v) for k,v in sorted(s.items())},"provenance":provenance}
    return {"id":digest(canonical(body)),**body}

def membership(r):
    return refs(x for slot in r["slots"].values() for x in slot)

def relation(a,b):
    x,y=membership(a),membership(b)
    if not x&y:
        return "DISJOINT"
    if x==y:
        return "EQUAL_MEMBERSHIP"
    if x<y:
        return "LEFT_CHILD" if any(x<=refs(s) for s in b["slots"].values()) else "CROSS_SLOT"
    if y<x:
        return "RIGHT_CHILD" if any(y<=refs(s) for s in a["slots"].values()) else "CROSS_SLOT"
    return "PARTIAL_OVERLAP"

def compose(universe,regions,evidence):
    universe=refs(universe)
    require(len({r["id"] for r in regions})==len(regions),"Duplicate region ID")
    require(all(membership(r)<=universe for r in regions),"Region outside source")
    conflicts=[]
    rejected=set()
    for i,a in enumerate(regions):
        for b in regions[i+1:]:
            k=relation(a,b)
            if k in ("EQUAL_MEMBERSHIP","CROSS_SLOT","PARTIAL_OVERLAP"):
                conflicts.append({"left":a["id"],"right":b["id"],"kind":k})
                rejected.update((a["id"],b["id"]))
    kept=[r for r in regions if r["id"] not in rejected]
    parent={}
    by_id={r["id"]:r for r in kept}
    for a in kept:
        candidates=[b for b in kept if a is not b and relation(a,b)=="LEFT_CHILD"]
        if candidates:
            candidates.sort(key=lambda b:(len(membership(b)),b["id"]))
            b=candidates[0]
            require(len(candidates)==1 or len(membership(b))<len(membership(candidates[1])),"Ambiguous parent")
            slot=next(k for k,v in b["slots"].items() if membership(a)<=refs(v))
            parent[a["id"]]=(b["id"],slot)
    def node(r):
        slots={}
        for k,values in r["slots"].items():
            children=[by_id[i] for i,p in parent.items() if p==(r["id"],k)]
            used=set().union(*(membership(c) for c in children))
            slots[k]={"children":[node(c) for c in sorted(children,key=lambda c:c["id"])],
                      "glyph_leaves":sorted(refs(values)-used)}
        return {"region_id":r["id"],"kind":r["kind"],"slots":slots}
    roots=[r for r in kept if r["id"] not in parent]
    used=set().union(*(membership(r) for r in roots))
    forest=[node(r) for r in sorted(roots,key=lambda r:r["id"])]
    residual=sorted(universe-used)
    def flatten(n):
        return [tuple(g) for s in n["slots"].values() for g in s["glyph_leaves"]]+[g for s in n["slots"].values() for c in s["children"] for g in flatten(c)]
    actual=[g for n in forest for g in flatten(n)]+residual
    require(len(actual)==len(set(actual))==len(universe) and set(actual)==universe,"Composition leaf conservation drift")
    return {"source_glyph_count":len(universe),"regions":regions,"evidence_only":evidence,
            "conflicts":conflicts,"unresolved_region_ids":sorted(rejected),
            "parent_edges":[{"child":i,"parent":p,"slot":s} for i,(p,s) in sorted(parent.items())],
            "forest":forest,"residual_glyph_refs":residual,"semantic_ast":"NOT_EVALUATED"}

def from_graph(graph,fractions=None,scope=None,components=None):
    universe=refs(x for run in graph["runs"] for x in run["glyph_refs"])|refs(graph["space_refs"])
    require(len(universe)==graph["source_glyph_count"] and digest(canonical(sorted(universe)))==graph["source_glyph_sha256"],"Source graph drift")
    runs={r["id"]:r["glyph_refs"] for r in graph["runs"]}
    regions=[]
    evidence=[]
    for h in graph["hypotheses"]:
        if h["kind"]=="SCRIPT" and h["status"]=="HYPOTHESIS" and len(h["alternatives"])==1:
            a=h["alternatives"][0]
            require(tuple(a["base_glyph_ref"]) in refs(runs[a["base_run"]]),"Script base drift")
            regions.append(region(a["kind"],{"base":[a["base_glyph_ref"]],"script":runs[a["script_run"]]},h["id"],universe))
        else:
            evidence.append({"kind":h["kind"],"source_id":h["id"],"status":h["status"]})
    if fractions is not None:
        require(fractions["candidate_id"]==graph["candidate_id"] and fractions["prior_graph_sha256"]==digest(canonical(graph)),"Fraction graph link drift")
        for f in fractions["fractions"]:
            l=f["layout"]
            if l:
                regions.append(region("FRACTION_LAYOUT",{"numerator":leaves(l["numerator"]),"denominator":leaves(l["denominator"])},[f["hypothesis_id"],f["bar_id"]],universe))
            else:
                evidence.append({"kind":"FRACTION_LAYOUT","source_id":f["hypothesis_id"],"status":f["status"]})
    if scope is not None:
        require(scope["candidate_id"]==graph["candidate_id"] and scope["source_graph_sha256"]==digest(canonical(graph)),"Scope graph link drift")
        for o in scope["operators"]:
            l=o["layout"]
            if l:
                slots={"operator":[l["operator_ref"]],"scope":leaves(l["scope"]),**{k:leaves(v) for k,v in l["bounds"].items()}}
                regions.append(region(o["operator_kind"]+"_LAYOUT",slots,o["prior_operator_sha256"],universe))
            else:
                evidence.append({"kind":o["operator_kind"],"source_ref":o["operator_ref"],"status":o["status"]})
    if components is not None:
        require(components["candidate_id"]==graph["candidate_id"] and refs(components["source_glyph_refs"])==universe,"Component graph link drift")
        for o in components["operators"]:
            evidence.extend({"kind":"DIFFERENTIAL_COMPONENT","source_ref":o["operator_ref"],"record":e} for e in o["differential_components"])
            evidence.extend({"kind":"OPERAND_FRAGMENT","source_ref":o["operator_ref"],"record":e} for e in o["operand_fragments"])
    return {"candidate_id":graph["candidate_id"],"source_graph_sha256":digest(canonical(graph)),**compose(universe,regions,evidence)}
