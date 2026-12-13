"""Native recursive scope hypotheses, separated from semantic interpretation."""
from collections import defaultdict
from math import isfinite
from .source import digest,require,valid_box,EvidenceStatus
from .spatial import SpatialGraph,SpatialRelation
from .layout import LayoutItem,LayoutSlot,LayoutNode,LayoutAlternative,ParseForest
from .recursive_layout import parse
from .side_order_evidence import native_ref

def rid(ref):
    return "R:"+":".join(map(str,ref))

def native_lines(raw):
    lines=defaultdict(list)
    for k,g in raw.items():
        if g.text and g.text.strip():
            lines[native_ref(k)[:2]].append(k)
    return tuple(tuple(sorted(v,key=native_ref)) for _,v in sorted(lines.items()))

def geometry(g):
    return g.size is not None and isfinite(g.size) and g.size>0 and valid_box(g.bbox) and len(g.origin)==2 and all(isfinite(v) for v in g.origin)

def base_token(g):
    return bool(g.text and (g.text.isalnum() or g.text in ")]}∂"))

def script_token(g):
    return bool(g.text and (g.text.isalnum() or g.text in "+−-±∓×·*/()[]{}.,′'"))

def attach(a,b):
    if not (geometry(a) and geometry(b) and base_token(a) and script_token(b)):
        return None
    h=a.size
    dy=b.origin[1]-a.origin[1]
    gap=b.bbox[0]-a.bbox[2]
    if b.size<=.78*h and .12*h<=abs(dy)<=.9*h and b.origin[0]>=a.origin[0] and -.4*h<=gap<=.4*h:
        return "upper" if dy<0 else "lower"
    return None

def peer(first,previous,b):
    if not all(geometry(g) for g in (first,previous,b)) or not script_token(b):
        return False
    h=min(first.size,b.size)
    gap=b.bbox[0]-previous.bbox[2]
    return h/max(first.size,b.size)>=.78 and abs(b.origin[1]-first.origin[1])<=.12*h and -.4*h<=gap<=.4*h and b.origin[0]>=previous.origin[0]

def native_nested(raw,universe,agreement,lines=None):
    """Only complete, contiguous native script chains; never jump a missing source item."""
    results=[]
    audit=[]
    for line in native_lines(raw) if lines is None else lines:
        if not set(line)&universe:
            continue
        def read(i,depth=0):
            if depth>=32 or i+1>=len(line):
                return None,i+1,False
            a=line[i]
            first=line[i+1]
            kind=attach(raw[a],raw[first])
            if kind is None:
                return None,i+1,False
            if a not in agreement or first not in agreement or a not in universe or first not in universe:
                return None,i+1,True
            items=[]
            j=i+1
            while j<len(line):
                k=line[j]
                if k not in universe or k not in agreement:
                    return None,j,True
                sub,end,bad=read(j,depth+1)
                if bad:
                    return None,end,True
                items.append(sub if sub else k)
                last=end-1 if sub else j
                j=end if sub else j+1
                if j==len(line):
                    break
                if not peer(raw[first],raw[line[last]],raw[line[j]]):
                    # A still-displaced, smaller or same-level token with no
                    # supported continuation is an unresolved extent, not a cut.
                    nxt=raw[line[j]]
                    if geometry(nxt) and abs(nxt.origin[1]-raw[first].origin[1])<=.12*min(nxt.size,raw[first].size) and nxt.size/raw[first].size<=1/.78 and nxt.size/raw[first].size>=.78:
                        return None,j,True
                    break
            return {"kind":"SCRIPT_LAYOUT","slots":{"base":(a,),kind:tuple(items)}},j,False
        for i,k in enumerate(line):
            if k not in universe or k not in agreement:
                continue
            tree,end,bad=read(i)
            if bad:
                audit.append(k)
            if tree and any(isinstance(item,dict) for name,slot in tree["slots"].items() if name!="base" for item in slot):
                results.append(tree)
    by={digest(t):t for t in results}
    return tuple(by[k] for k in sorted(by)),tuple(sorted(set(audit)))

def legacy_tree(x):
    k=x["kind"]
    if k=="GLYPH":
        return rid(x["ref"])
    if k=="SEQUENCE_LAYOUT":
        return {"kind":"SEQUENCE_LAYOUT","slots":{"items":tuple(legacy_tree(c) for c in x["children"])}}
    # No implicit conversion of unsupported legacy syntax.
    raise ValueError("Unsupported legacy scope node "+k)

def scope_forest(record,raw,scope,components,lines=None):
    old=parse(record)
    graph=old["graph"]
    forest=old["forest"]
    refs={r.local_id:r for r in forest.universe}
    u=set(refs)
    agree={m["raw"] for m in record["raw_mappings"] if m["status"]=="ACTIVE_MUTUAL" and m.get("unicode_relation")=="AGREE"}
    native,audit=native_nested(raw,u,agree,lines)
    proposals=[("NATIVE_NESTED_SCRIPT",t,digest(t)) for t in native]
    partial=[]
    require(len({rid(o["operator_ref"]) for o in scope["operators"]})==len(scope["operators"]),"Duplicate scope anchor")
    prior={rid(o["operator_ref"]):o for o in scope["operators"]}
    for o in scope["operators"]:
        if o["layout"] is not None:
            l=o["layout"]
            require(not l["bounds"] and o["family"]=="ROOT","Unexpected legacy full scope")
            tree={"kind":o["operator_kind"]+"_LAYOUT","slots":{"operator":(rid(l["operator_ref"]),),"scope":(legacy_tree(l["scope"]),)}}
            proposals.append(("PRIOR_ROOT_SCOPE_HYPOTHESIS",tree,digest(o)))
    require({rid(o["operator_ref"]) for o in components["operators"]}==set(prior),"Operator roster drift")
    for o in components["operators"]:
        anchor=rid(o["operator_ref"])
        require(anchor in u and o["prior_scope_sha256"]==digest(prior[anchor]),"Prior scope link drift")
        for f in o["operand_fragments"]:
            require({rid(r) for r in f["glyph_refs"]}<=u,"Foreign fragment leaf")
        for d in o["differential_components"]:
            require({rid(r) for r in d["refs"]}<=u,"Foreign differential leaf")
        partial.append(o)
    rels=list(graph.relations)
    alternatives=list(forest.alternatives)
    extra=[]
    for route,tree,provenance in proposals:
        nodes=[]
        seen=set()
        nested=0
        def convert(t,path):
            nonlocal nested
            if isinstance(t,str):
                require(t in u and t not in seen,"Foreign or duplicate scope leaf")
                seen.add(t)
                return LayoutItem(source=refs[t])
            node_id="scope:"+digest([route,provenance,path])
            slots=[]
            for name,items in t["slots"].items():
                nested+=sum(isinstance(c,dict) for c in items)
                slots.append(LayoutSlot(name,tuple(convert(c,(*path,name,i)) for i,c in enumerate(items))))
            nodes.append(LayoutNode(node_id,t["kind"],tuple(slots),()))
            return LayoutItem(node_id=node_id)
        root=convert(tree,())
        # Ordered provenance is supplied by the native or prior evidence record,
        # not by a new semantic relation or artificial glyph-to-glyph ordering.
        alt=LayoutAlternative("scope:"+digest([route,provenance]),tuple(nodes),(root,),tuple(refs[k] for k in sorted(u-seen)),(route,provenance))
        alternatives.append(alt)
        extra.append({"route":route,"alternative_id":alt.alternative_id,"leaf_count":len(seen),"nested_edges":nested,"provenance":provenance})
    new=ParseForest(graph.id,forest.universe,tuple(alternatives))
    new.validate(graph)
    require(new.alternatives[:len(forest.alternatives)]==forest.alternatives,"Baseline parse changed")
    return {"candidate_id":record["candidate_id"],"prior_fusion_sha256":digest(record),"baseline_parse_sha256":digest(old),
            "graph":graph,"forest":new,"new_scope_alternatives":tuple(extra),"native_extent_abstentions":audit,
            "operator_components":tuple(partial),"component_status":"EVIDENCE_ONLY","semantic_ast":"NOT_EVALUATED"}
