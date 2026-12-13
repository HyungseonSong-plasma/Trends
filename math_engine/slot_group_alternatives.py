"""Local ordered script groups; preserve old parses and all competing evidence."""
from collections import defaultdict
from .source import digest,require
from .recursive_layout import chain
from .forest_composition import restore
from .rollback_alternatives import topology
from .layout import LayoutItem,LayoutSlot,LayoutNode,LayoutAlternative,ParseForest

def ordered_groups(targets,horizontal):
    targets=set(targets)
    edges={(a,b) for a,b in horizontal if a in targets and b in targets}
    adj={k:set() for k in targets}
    for a,b in edges:
        adj[a].add(b);adj[b].add(a)
    remaining=set(targets)
    out=[]
    while remaining:
        component={min(remaining)}
        todo=list(component)
        while todo:
            for k in sorted(adj[todo.pop()]-component):
                component.add(k);todo.append(k)
        remaining-=component
        order=chain(component,edges)
        if order is None:
            out.extend(( (k,), "UNRESOLVED_COMPONENT_SINGLETON",tuple(sorted(component))) for k in sorted(component))
        else:
            out.append((order,"ORDERED_COMPONENT",tuple(sorted(component))))
    return tuple(out)

def refine(record,max_groups=64):
    if record is None:
        return None
    graph,forest=restore(record)
    require(forest.selected_alternative_id is None,"Unexpected selected interpretation")
    refs={r.local_id:r for r in forest.universe}
    require(len(refs)==len(forest.universe),"Duplicate local source ID")
    edges={}
    incoming=defaultdict(set)
    slots=defaultdict(set)
    for r in graph.relations:
        require(len(r.sources)==len(r.targets)==1,"Expected pairwise graph")
        a,b=r.sources[0].local_id,r.targets[0].local_id
        e=(r.kind,a,b)
        require(e not in edges,"Duplicate graph edge")
        edges[e]=r.relation_id
        if r.kind in ("UPPER","LOWER"):
            incoming[b].add(r.relation_id);slots[(a,r.kind)].add(b)
    horizontal={(a,b) for k,a,b in edges if k=="HORIZONTAL"}
    added={k for k,e in record["added_relation_evidence"]}
    require(added<=set(edges.values()),"Missing augmentation evidence")
    lost={ch["node"][1].removeprefix("script:") for ch in record["changes"] if ch["kind"]=="ABSENT" and ch["node"][0]=="SCRIPT_LAYOUT"}
    require(len(lost)==len(record["changes"]) and bool(lost),"Unexpected lost-node diagnosis")
    baseline=next(a for a in forest.alternatives if a.alternative_id=="structured")
    by={n.node_id:n for n in baseline.nodes}
    def subtree(it):
        if it.source is not None:return (),{it.source.local_id}
        n=by[it.node_id]
        nodes=[n];leaves=set()
        for s in n.slots:
            for i in s.items:
                ns,ls=subtree(i);nodes.extend(ns);leaves.update(ls)
        return tuple(nodes),leaves
    baseline_roots=tuple((r,*subtree(r)) for r in baseline.roots)
    signatures={topology(a):a.alternative_id for a in forest.alternatives}
    new=[];groups=[];audits=[];seen=set();covered=set()
    for d in record["attempt_unresolved"]:
        if d["kind"]!="UNORDERED_SCRIPT_SEEDS" or d["base"] not in lost:continue
        base,k=d["base"],d["slot"]
        require((base,k) not in seen,"Duplicate affected slot")
        seen.add((base,k))
        targets=set(d["targets"])
        require(targets==slots[(base,k)] and base not in targets,"Slot seed drift")
        attachment={edges[(k,base,t)] for t in targets}
        require(bool(added&attachment),"Missing new slot evidence")
        choices=ordered_groups(targets,horizontal)
        retained=choices[:max_groups]
        audits.append({"base":base,"slot":k,"targets":tuple(sorted(targets)),"group_count":len(choices),"status":"COMPLETE_LOCAL_GROUPS" if len(choices)==len(retained) else "GROUP_LIMIT"})
        for order,status,component in retained:
            owned={base,*order}
            require(all(refs[x].kind=="glyph" for x in owned),"Non-glyph script seed")
            ae=tuple(edges[(k,base,t)] for t in order)
            he=tuple(edges[("HORIZONTAL",a,b)] for a,b in zip(order,order[1:]))
            evidence=ae+he
            covered.update(ae)
            node=LayoutNode("group:"+digest((base,k,order)),"SCRIPT_LAYOUT",(LayoutSlot("base",(LayoutItem(source=refs[base]),)),LayoutSlot(k.lower(),tuple(LayoutItem(source=refs[t]) for t in order))),evidence)
            nodes=[node];roots=[LayoutItem(node_id=node.node_id)];used=set(owned)
            # Include only completely disjoint original roots; no clipping or replacement.
            for r,ns,ls in baseline_roots:
                if not used&ls:
                    roots.append(r);nodes.extend(ns);used.update(ls)
            alt=LayoutAlternative("slot:"+digest((forest.id,base,k,order)),tuple(nodes),tuple(roots),tuple(refs[x] for x in sorted(set(refs)-used)),("LOCAL_SCRIPT_GROUP_HYPOTHESIS",*evidence))
            alt.validate(forest.universe,set(edges.values()))
            sig=topology(alt);novel=sig not in signatures
            if novel:
                new.append(alt);signatures[sig]=alt.alternative_id
            groups.append({"base":base,"slot":k,"ordered_targets":order,"component":component,"group_status":status,"omitted_targets":tuple(sorted(targets-set(order))),
                           "attachment_ids":ae,"horizontal_ids":he,"new_attachment_ids":tuple(sorted(added&set(ae))),
                           "competing_incoming_ids":tuple(sorted({x for t in order for x in incoming[t]}-set(ae))),
                           "alternative_id":signatures[sig],"novel":novel,"scope_completeness":"UNKNOWN","group_topology_sha256":digest((base,k,order))})
    require({a for a,k in seen}==lost,"Not all lost anchors represented in audit")
    final=ParseForest(graph.id,forest.universe,forest.alternatives+tuple(new))
    final.validate(graph)
    require(final.alternatives[:len(forest.alternatives)]==forest.alternatives,"Original alternative lost")
    relevant={edges[(k,a,t)] for a,k in seen for t in slots[(a,k)]}
    return {"candidate_id":record["candidate_id"],"prior_forest_sha256":forest.id,"graph_sha256":graph.id,"source_leaves":len(refs),
            "prior_alternative_ids":tuple(a.alternative_id for a in forest.alternatives),"new_alternatives":tuple(new),"final_forest_sha256":final.id,
            "groups":tuple(groups),"slots":tuple(audits),"covered_attachment_ids":tuple(sorted(covered)),"uncovered_attachment_ids":tuple(sorted(relevant-covered)),
            "covered_added_ids":tuple(sorted(covered&added)),"relevant_added_ids":tuple(sorted(relevant&added)),
            "selection":"NONE","scope_completeness":"UNKNOWN","semantic_ast":"BLOCKED"}
