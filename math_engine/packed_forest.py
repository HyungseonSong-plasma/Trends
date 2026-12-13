"""Factored maximal disjoint root choices and conservative slot substitution.

Factor counts are counts of supplied hypotheses, not mathematical parses.
No Cartesian product is materialized and no final alternative is selected.
"""
from collections import defaultdict
from math import prod
from .source import canonical,digest,require
from .forest_composition import restore,compose,leaves,maximal_disjoint
from .layout import LayoutItem,LayoutSlot,LayoutNode,LayoutAlternative,ParseForest

def frozen(x):
    return tuple(frozen(v) for v in x) if isinstance(x,(list,tuple)) else x

def factors(trees,*,max_states=4096,max_solutions=64,max_roots=32):
    keys=tuple(sorted(trees))
    memberships={k:leaves(trees[k]) for k in keys}
    conflicts={k:set() for k in keys}
    owners=defaultdict(list)
    for k in keys:
        for v in memberships[k]:
            for j in owners[v]:
                conflicts[k].add(j)
                conflicts[j].add(k)
            owners[v].append(k)
    remaining=set(keys)
    groups=[]
    while remaining:
        seed=min(remaining)
        comp={seed}
        todo=[seed]
        while todo:
            for v in sorted(conflicts[todo.pop()]-comp):
                comp.add(v)
                todo.append(v)
        remaining-=comp
        compat={k:comp-conflicts[k]-{k} for k in comp}
        choices,states,status=maximal_disjoint(tuple(sorted(comp)),compat,max_states,max_solutions,max_roots)
        groups.append({"roots":tuple(sorted(comp)),"choices":choices,"search_states":states,"status":status})
    complete=all(g["status"]=="COMPLETE" for g in groups)
    return {"components":tuple(groups),"status":"COMPLETE" if complete else "INCOMPLETE",
            "combination_count":(prod(len(g["choices"]) for g in groups) if groups else 0) if complete else None,
            "local_choice_count":sum(len(g["choices"]) for g in groups),
            "search_states":sum(g["search_states"] for g in groups)}

def represented(combo,packed,trees):
    chosen=set(combo)
    if len(chosen)!=len(combo) or not chosen<=trees.keys():
        return False
    for c in packed["components"]:
        local=chosen&set(c["roots"])
        if not local:
            return False
        if c["status"]=="COMPLETE":
            if tuple(sorted(local)) not in c["choices"]:
                return False
        else:
            # Verify maximal disjointness directly, not presence in a
            # truncated list. Do not assert the incomplete list is exhaustive.
            occupied=set()
            for k in local:
                m=leaves(trees[k])
                if occupied&m:
                    return False
                occupied.update(m)
            if any(not occupied&leaves(trees[k]) for k in set(c["roots"])-local):
                return False
    return True

def linear(t):
    """Explicit leaf order only for the supported child topologies."""
    if t[0]=="LEAF":
        return (t[1],)
    slots=dict(t[2])
    if t[1]=="SEQUENCE_LAYOUT" and set(slots)=={"items"}:
        order=slots["items"]
    elif t[1]=="SCRIPT_LAYOUT" and "base" in slots and set(slots) in ({"base","upper"},{"base","lower"}):
        order=slots["base"]+slots[next(k for k in slots if k!="base")]
    else:
        return None
    parts=[linear(i) for i in order]
    if any(p is None for p in parts):
        return None
    return tuple(v for p in parts for v in p)

def eligible_slot(kind,name):
    return ((kind=="SEQUENCE_LAYOUT" and name=="items") or
            (kind=="SCRIPT_LAYOUT" and name in ("upper","lower")) or
            (kind=="FRACTION_LAYOUT" and name in ("numerator","denominator")) or
            (kind.endswith("ROOT_LAYOUT") and name=="scope"))

def substitutions(outer,child):
    if not leaves(child)<leaves(outer):
        return ()
    order=linear(child)
    if not order or child[0]=="LEAF":
        return ()
    seq=tuple(("LEAF",k) for k in order)
    results=[]
    def walk(t,path):
        if t[0]=="LEAF":
            return
        for si,(name,items) in enumerate(t[2]):
            def replace_items(new):
                slots=list(t[2])
                slots[si]=(name,new)
                return ("NODE",t[1],tuple(slots))
            if eligible_slot(t[1],name):
                for i in range(len(items)-len(seq)+1):
                    if items[i:i+len(seq)]==seq:
                        results.append((path+(name,i),replace_items(items[:i]+(child,)+items[i+len(seq):])))
            for i,it in enumerate(items):
                before=len(results)
                walk(it,path+(name,i))
                for j in range(before,len(results)):
                    p,changed=results[j]
                    results[j]=(p,replace_items(items[:i]+(changed,)+items[i+1:]))
    walk(outer,())
    return tuple(results)

def pack(record,prior,*,max_substitutions=64):
    graph,forest=restore(record)
    require(prior["candidate_id"]==record["candidate_id"] and prior["prior_graph_sha256"]==graph.id and prior["prior_forest_sha256"]==forest.id,"Prior identity drift")
    # Recompute the frozen R1D44 output, not merely accept its counts.
    require(canonical(compose(record))==canonical(prior),"Prior composition replay drift")
    trees={h["id"]:frozen(h["tree"]) for h in prior["root_hypotheses"]}
    require(all(digest(t)==k for k,t in trees.items()),"Root topology drift")
    base=factors(trees)
    require(all(represented(c,base,trees) for c in prior["maximal_combinations"]),"Prior choice not represented")
    if prior["search_status"]=="COMPLETE" and base["status"]=="COMPLETE":
        require(base["combination_count"]==len(prior["maximal_combinations"]),"Complete count mismatch")
    refs={r.local_id:r for r in forest.universe}
    expanded=dict(trees)
    new={}
    audit=[]
    capped=False
    # Only examine previous strict containment conflicts, never change a
    # source region or make arbitrary permutations of its slot items.
    for a,b,kind in prior["pair_audit"]:
        if kind!="CONTAINMENT_WITHOUT_SUBTREE":
            continue
        outer,child=(a,b) if leaves(trees[b])<leaves(trees[a]) else (b,a)
        options=substitutions(trees[outer],trees[child])
        ids=[]
        for path,t in options:
            k=digest(t)
            require(leaves(t)==leaves(trees[outer]),"Substitution changes outer ownership")
            if k not in expanded and len(new)>=max_substitutions:
                capped=True
                continue
            ids.append(k)
            prov=(outer,child,path)
            if k in new:
                new[k]["provenance"].append(prov)
                continue
            if k in expanded:
                continue
            nodes=[]
            used=set()
            def convert(x):
                if x[0]=="LEAF":
                    v=x[1]
                    require(v in refs and v not in used,"Substitution leaf ownership violation")
                    used.add(v)
                    return LayoutItem(source=refs[v])
                node=LayoutNode("packed:"+digest(x),x[1],tuple(LayoutSlot(name,tuple(convert(c) for c in items)) for name,items in x[2]),())
                nodes.append(node)
                return LayoutItem(node_id=node.node_id)
            root=convert(t)
            alt=LayoutAlternative("substitution:"+k,tuple(nodes),(root,),tuple(refs[v] for v in sorted(set(refs)-used)),("ORDERED_SLOT_SUBSTITUTION",outer,child))
            alt.validate(forest.universe,{r.relation_id for r in graph.relations})
            expanded[k]=t
            new[k]={"id":k,"tree":t,"alternative":alt,"provenance":[prov],"scope_completeness":"UNKNOWN"}
        audit.append({"outer":outer,"child":child,"substitution_ids":tuple(sorted(set(ids))),"status":"SUPPORTED_ORDERED_SUBSTITUTION" if ids else "LIMIT" if options else "UNRESOLVED_CONTAINMENT"})
    final=ParseForest(graph.id,forest.universe,forest.alternatives+tuple(new[k]["alternative"] for k in sorted(new)))
    final.validate(graph)
    require(final.alternatives[:len(forest.alternatives)]==forest.alternatives,"Prior alternative changed")
    for v in new.values():
        v["provenance"]=tuple(v["provenance"])
    return {"candidate_id":record["candidate_id"],"prior_composition_sha256":digest(prior),"prior_forest_sha256":forest.id,
            "original_alternative_ids":tuple(a.alternative_id for a in forest.alternatives),"source_leaves":len(refs),
            "base_factors":base,"expanded_factors":factors(expanded),"substitution_audit":tuple(audit),
            "substitution_status":"INCOMPLETE" if capped else "COMPLETE_ONE_STEP",
            "new_hypotheses":tuple(new[k] for k in sorted(new)),"expanded_forest_sha256":final.id,
            "selected_alternative_id":None,"scope_completeness":"UNKNOWN","semantic_ast":"NOT_EVALUATED"}
