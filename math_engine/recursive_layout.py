"""Conservative recursive layout hypotheses from fused source-owned relations."""
from collections import defaultdict
from .source import SourceRef,digest,require
from .spatial import SpatialGraph,SpatialRelation
from .source import EvidenceStatus
from .layout import LayoutItem,LayoutSlot,LayoutNode,LayoutAlternative,ParseForest

def chain(seeds,horizontal):
    s=set(seeds)
    if not s:
        return None
    if len(s)==1:
        return tuple(s)
    outgoing=defaultdict(set)
    incoming=defaultdict(set)
    for a,b in horizontal:
        if a in s and b in s:
            outgoing[a].add(b)
            incoming[b].add(a)
    if any(len(outgoing[k])>1 or len(incoming[k])>1 for k in s):
        return None
    starts=[k for k in s if not incoming[k]]
    if len(starts)!=1:
        return None
    out=[]
    k=starts[0]
    while k not in out:
        out.append(k)
        if not outgoing[k]:
            return tuple(out) if len(out)==len(s) else None
        k=next(iter(outgoing[k]))
    return None

def parse(record):
    ids=tuple(record["layout_universe"])
    u=set(ids)
    require(len(ids)==len(u) and bool(u),"Invalid fused universe")
    raw={"R:"+":".join(map(str,r)) for r in record["source_glyph_refs"]}
    require(len(raw)==len(record["source_glyph_refs"]) and raw<=u and all(k.startswith("P:") for k in u-raw),"Source ownership drift")
    refs={k:SourceRef(record["bundle_id"],"glyph" if k in raw else "paint",k) for k in ids}
    edges=tuple((e["kind"],e["source"],e["target"]) for e in record["projected_edges"])
    require(len(edges)==len(set(edges)) and all(a in u and b in u and a!=b for _,a,b in edges),"Invalid fused relation")
    edge_ids={e:digest([record["candidate_id"],e]) for e in edges}
    graph=SpatialGraph(digest([record["bundle_id"],record["candidate_id"]]),tuple(refs[k] for k in ids),
        tuple(SpatialRelation(edge_ids[e],e[0],(refs[e[1]],),(refs[e[2]],),("fused_projected_edge",),EvidenceStatus.INFERRED) for e in edges),())
    horizontal={(a,b) for k,a,b in edges if k=="HORIZONTAL"}
    incoming=defaultdict(set)
    slots=defaultdict(lambda:defaultdict(set))
    for k,a,b in edges:
        if k in ("UPPER","LOWER"):
            require(a in raw and b in raw,"Script endpoint kind")
            incoming[b].add((k,a))
            slots[a][k].add(b)
    unresolved=[]
    selected={}
    for a,ss in sorted(slots.items()):
        selected[a]={}
        for k,targets in sorted(ss.items()):
            if any(len(incoming[b])!=1 for b in targets):
                unresolved.append({"kind":"COMPETING_ATTACHMENT","base":a,"slot":k,"targets":sorted(targets)})
                continue
            ordered=chain(targets,horizontal)
            if ordered is None:
                unresolved.append({"kind":"UNORDERED_SCRIPT_SEEDS","base":a,"slot":k,"targets":sorted(targets)})
                continue
            selected[a][k]=ordered
    # Build recursively from directed evidence. A child can itself own scripts.
    regions={}
    failed=set()
    visiting=set()
    def script(a):
        if a in regions:
            return regions[a]
        if a in failed or not selected.get(a):
            return None
        if a in visiting:
            raise ValueError("script cycle")
        visiting.add(a)
        spec={"base":(a,)}
        used={a}
        evidence=[]
        for k,children in sorted(selected[a].items()):
            members=set()
            for b in children:
                sub=script(b)
                part=sub["members"] if sub else {b}
                if members&part or used&part:
                    visiting.remove(a)
                    failed.add(a)
                    unresolved.append({"kind":"SCRIPT_SUBTREE_OVERLAP","base":a})
                    return None
                members.update(part)
                evidence.append(edge_ids[(k,a,b)])
            spec[k.lower()]=tuple(children)
            used.update(members)
            evidence.extend(edge_ids[("HORIZONTAL",x,y)] for x,y in zip(children,children[1:]))
        visiting.remove(a)
        r={"id":"script:"+a,"kind":"SCRIPT_LAYOUT","slots":spec,"members":used,"evidence":tuple(evidence),"anchor":a}
        regions[a]=r
        return r
    try:
        for a in sorted(selected):
            script(a)
    except ValueError as exc:
        if str(exc)!="script cycle":
            raise
        unresolved.append({"kind":"CYCLIC_SCRIPT_EVIDENCE"})
        regions={}
    candidates=list(regions.values())
    # Fraction side order is established on top-level seeds after collapsing
    # complete script subtrees. Never infer a horizontal order from IDs.
    sides=defaultdict(lambda:defaultdict(set))
    for k,a,b in edges:
        if k in ("ABOVE_RULE","BELOW_RULE"):
            require(a in u-raw and b in raw,"Fraction endpoint kind")
            sides[a][k].add(b)
    for a,ss in sorted(sides.items()):
        spec={"rule":(a,)}
        used={a}
        evidence=[]
        valid=True
        for k,name in (("ABOVE_RULE","numerator"),("BELOW_RULE","denominator")):
            seeds=ss.get(k,set())
            covered=set()
            for b in seeds:
                sub=regions.get(b)
                if sub and sub["members"]<=seeds:
                    covered.update(sub["members"]-{b})
            tops=seeds-covered
            order=chain(tops,horizontal)
            if order is None:
                valid=False
                break
            members=set()
            for b in order:
                sub=regions.get(b)
                part=sub["members"] if sub else {b}
                if not part<=seeds or members&part or used&part:
                    valid=False
                    break
                members.update(part)
            if not valid or members!=seeds:
                valid=False
                break
            used.update(members)
            spec[name]=order
            evidence.extend(edge_ids[(k,a,b)] for b in sorted(seeds))
            evidence.extend(edge_ids[("HORIZONTAL",x,y)] for x,y in zip(order,order[1:]))
        if valid:
            candidates.append({"id":"fraction:"+a,"kind":"FRACTION_LAYOUT","slots":spec,"members":used,"evidence":tuple(evidence),"anchor":a})
        else:
            unresolved.append({"kind":"UNRESOLVED_FRACTION_SIDE","rule":a,"above":sorted(ss.get("ABOVE_RULE",())),"below":sorted(ss.get("BELOW_RULE",()))})
    # Slot expansion is evidence-backed: a script subtree may fit only where
    # its anchor is a declared slot item. Equal or crossing claims abstain.
    def slot_members(r,k):
        out=set()
        for a in r["slots"][k]:
            child=regions.get(a)
            if child and child is not r and child["members"]<=r["members"] and k!="base":
                out.update(child["members"])
            else:
                out.add(a)
        return out
    rejected=set()
    for i,a in enumerate(candidates):
        for b in candidates[i+1:]:
            x,y=a["members"],b["members"]
            if not x&y:
                continue
            ok=(x<y and any(x<=slot_members(b,k) for k in b["slots"])) or (y<x and any(y<=slot_members(a,k) for k in a["slots"]))
            if not ok:
                rejected.update((a["id"],b["id"]))
                unresolved.append({"kind":"REGION_OWNERSHIP_CONFLICT","left":a["id"],"right":b["id"]})
    # A rejected child cannot silently survive through a parent's expanded
    # scope. Reject ancestors that depend on its exact subtree membership.
    changed=True
    while changed:
        changed=False
        for a in candidates:
            if a["id"] in rejected:
                continue
            if any(b["id"] in rejected and b["members"]<a["members"] for b in candidates):
                rejected.add(a["id"])
                changed=True
    kept={r["id"]:r for r in candidates if r["id"] not in rejected}
    scripts={r["anchor"]:r for r in kept.values() if r["kind"]=="SCRIPT_LAYOUT"}
    nodes=[]
    child_ids=set()
    for r in sorted(kept.values(),key=lambda r:r["id"]):
        ls=[]
        for k,values in r["slots"].items():
            items=[]
            for a in values:
                sub=scripts.get(a)
                if sub and sub is not r and k!="base" and sub["members"]<r["members"]:
                    items.append(LayoutItem(node_id=sub["id"]))
                    child_ids.add(sub["id"])
                else:
                    items.append(LayoutItem(source=refs[a]))
            ls.append(LayoutSlot(k,tuple(items)))
        nodes.append(LayoutNode(r["id"],r["kind"],tuple(ls),r["evidence"]))
    roots=[r for r in kept.values() if r["id"] not in child_ids]
    owned=set().union(*(r["members"] for r in roots))
    flat=LayoutAlternative("unresolved",(),(),tuple(refs[k] for k in sorted(u)),("all_source_evidence_preserved",))
    alternatives=[flat]
    if roots:
        alternatives.append(LayoutAlternative("structured",tuple(nodes),tuple(LayoutItem(node_id=r["id"]) for r in sorted(roots,key=lambda r:r["id"])),tuple(refs[k] for k in sorted(u-owned)),("partial_layout_hypothesis",)))
    forest=ParseForest(graph.id,tuple(refs[k] for k in ids),tuple(alternatives))
    forest.validate(graph)
    used_edges={e for n in nodes for e in n.relation_ids}
    return {"candidate_id":record["candidate_id"],"prior_fusion_sha256":digest(record),"graph":graph,"forest":forest,
            "unresolved":unresolved,"unresolved_relation_ids":sorted(set(edge_ids.values())-used_edges),
            "counts":{"source_leaves":len(u),"raw_leaves":len(raw),"path_leaves":len(u-raw),"layout_nodes":len(nodes),
                      "scripts":sum(n.kind=="SCRIPT_LAYOUT" for n in nodes),"fractions":sum(n.kind=="FRACTION_LAYOUT" for n in nodes),
                      "nested_edges":len(child_ids),"structured_leaves":len(owned),"residual_leaves":len(u-owned),
                      "unresolved_diagnostics":len(unresolved),"relations_used":len(used_edges),"relations_unresolved":len(edge_ids)-len(used_edges)},
            "scope_status":"PARTIAL_LAYOUT_HYPOTHESES_ONLY","semantic_ast":"NOT_EVALUATED"}
