"""Bounded, non-selecting composition of provenance-backed layout alternatives."""
from collections import defaultdict
from .source import SourceRef,EvidenceStatus,canonical,digest,require
from .spatial import SpatialGraph,SpatialRelation,AlternativeGroup
from .layout import LayoutItem,LayoutSlot,LayoutNode,LayoutAlternative,ParseForest

def restore(record):
    g=record["graph"]
    f=record["forest"]
    def ref(x):
        return SourceRef(**x)
    def item(x):
        return LayoutItem(node_id=x["node_id"],source=ref(x["source"]) if x["source"] is not None else None)
    graph=SpatialGraph(g["page_ir_id"],tuple(ref(x) for x in g["nodes"]),
        tuple(SpatialRelation(x["relation_id"],x["kind"],tuple(ref(v) for v in x["sources"]),tuple(ref(v) for v in x["targets"]),tuple(x["evidence"]),EvidenceStatus(x["status"])) for x in g["relations"]),
        tuple(AlternativeGroup(x["group_id"],tuple(x["relation_ids"])) for x in g["alternatives"]))
    alternatives=[]
    for a in f["alternatives"]:
        nodes=tuple(LayoutNode(n["node_id"],n["kind"],tuple(LayoutSlot(s["name"],tuple(item(v) for v in s["items"])) for s in n["slots"]),tuple(n["relation_ids"])) for n in a["nodes"])
        alternatives.append(LayoutAlternative(a["alternative_id"],nodes,tuple(item(x) for x in a["roots"]),tuple(ref(x) for x in a["residual"]),tuple(a["evidence"])))
    forest=ParseForest(f["graph_id"],tuple(ref(x) for x in f["universe"]),tuple(alternatives),f["selected_alternative_id"])
    require(canonical(graph)==canonical(g) and canonical(forest)==canonical(f),"Typed roundtrip drift")
    require(forest.selected_alternative_id is None,"Unexpected selected prior parse")
    forest.validate(graph)
    return graph,forest

def leaves(t):
    if t[0]=="LEAF":
        return frozenset((t[1],))
    return frozenset(x for _,items in t[2] for i in items for x in leaves(i))

def subtrees(t):
    if t[0]=="LEAF":
        return frozenset()
    return frozenset((t,))|frozenset(x for _,items in t[2] for i in items for x in subtrees(i))

def maximal_disjoint(keys,compat,max_states=4096,max_solutions=64,max_roots=32):
    # Bron-Kerbosch on the compatibility graph. No confidence ranking.
    if len(keys)>max_roots:
        return (),0,"ROOT_LIMIT"
    states=0
    solutions=[]
    stop=None
    def search(chosen,p,x):
        nonlocal states,stop
        if stop:
            return
        if states>=max_states:
            stop="STATE_LIMIT"
            return
        states+=1
        if not p and not x:
            if len(solutions)>=max_solutions:
                stop="SOLUTION_LIMIT"
                return
            solutions.append(tuple(sorted(chosen)))
            return
        pivot=min(p|x,key=lambda k:(-len(p&compat[k]),k))
        for k in sorted(p-compat[pivot]):
            search(chosen|{k},p&compat[k],x&compat[k])
            if stop:
                return
            p.remove(k)
            x.add(k)
    if keys:
        search(set(),set(keys),set())
    return tuple(sorted(solutions)),states,stop or "COMPLETE"

def compose(record,*,max_states=4096,max_solutions=64,max_roots=32):
    graph,forest=restore(record)
    refs={r.local_id:r for r in forest.universe}
    require(len(refs)==len(forest.universe),"Nonunique local leaf ID")
    trees={}
    origins=defaultdict(set)
    node_relations=defaultdict(set)
    node_origins=defaultdict(set)
    original_sets=set()
    for alt in forest.alternatives:
        by={n.node_id:n for n in alt.nodes}
        def walk(it):
            if it.source is not None:
                return ("LEAF",it.source.local_id)
            n=by[it.node_id]
            t=("NODE",n.kind,tuple(sorted((s.name,tuple(walk(c) for c in s.items)) for s in n.slots)))
            sig=digest(t)
            node_relations[sig].update(n.relation_ids)
            node_origins[sig].add((alt.alternative_id,n.node_id))
            return t
        ids=[]
        for root in alt.roots:
            t=walk(root)
            k=digest(t)
            require(k not in trees or trees[k]==t,"Topology hash collision")
            trees[k]=t
            origins[k].add(alt.alternative_id)
            ids.append(k)
        original_sets.add(tuple(sorted(ids)))
    keys=tuple(sorted(trees))
    memberships={k:leaves(trees[k]) for k in keys}
    subs={k:subtrees(trees[k]) for k in keys}
    compat={k:set() for k in keys}
    audit=[]
    for i,a in enumerate(keys):
        for b in keys[i+1:]:
            if not memberships[a]&memberships[b]:
                compat[a].add(b)
                compat[b].add(a)
                kind="DISJOINT"
            elif trees[a] in subs[b] or trees[b] in subs[a]:
                kind="EXACT_SUBTREE"
            elif memberships[a]==memberships[b]:
                kind="EQUAL_LEAVES_DIFFERENT_TOPOLOGY"
            elif memberships[a]<memberships[b] or memberships[b]<memberships[a]:
                kind="CONTAINMENT_WITHOUT_SUBTREE"
            else:
                kind="PARTIAL_OVERLAP"
            audit.append((a,b,kind))
    combos,states,status=maximal_disjoint(keys,compat,max_states,max_solutions,max_roots)
    novel=[]
    # Original alternatives are kept by immutable reference; incomplete
    # search never replaces them or asserts that the emitted set is exhaustive.
    for combo in combos:
        if combo in original_sets:
            continue
        nodes=[]
        used=set()
        covered=set()
        def convert(t):
            if t[0]=="LEAF":
                k=t[1]
                require(k not in used and k in refs,"Duplicate/foreign composed leaf")
                used.add(k)
                return LayoutItem(source=refs[k])
            sig=digest(t)
            covered.add(sig)
            n=LayoutNode("joint:"+sig,t[1],tuple(LayoutSlot(name,tuple(convert(c) for c in items)) for name,items in t[2]),tuple(sorted(node_relations[sig])))
            nodes.append(n)
            return LayoutItem(node_id=n.node_id)
        roots=tuple(convert(trees[k]) for k in combo)
        alt=LayoutAlternative("joint:"+digest(combo),tuple(nodes),roots,tuple(refs[k] for k in sorted(set(refs)-used)),
                              ("BOUNDED_DISJOINT_ROOT_COMPOSITION",*combo))
        alt.validate(forest.universe,{r.relation_id for r in graph.relations})
        represented=tuple(k for k in keys if k in covered or k in combo)
        novel.append({"alternative":alt,"root_hypotheses":combo,"represented_hypotheses":represented,
                      "node_provenance":tuple((k,tuple(sorted(node_origins[k]))) for k in sorted(covered)),
                      "structured_leaves":len(used),"residual_leaves":len(refs)-len(used),"scope_completeness":"UNKNOWN"})
    final=ParseForest(graph.id,forest.universe,forest.alternatives+tuple(x["alternative"] for x in novel))
    final.validate(graph)
    require(final.alternatives[:len(forest.alternatives)]==forest.alternatives,"Original alternatives lost")
    return {"candidate_id":record["candidate_id"],"prior_graph_sha256":graph.id,"prior_forest_sha256":forest.id,
            "source_leaves":len(refs),"original_alternative_ids":tuple(a.alternative_id for a in forest.alternatives),
            "root_hypotheses":tuple({"id":k,"tree":trees[k],"origins":tuple(sorted(origins[k])),"leaves":tuple(sorted(memberships[k]))} for k in keys),
            "pair_audit":tuple(audit),"search_status":status,"search_states":states,"maximal_combinations":combos,
            "new_alternatives":tuple(novel),"composed_forest_sha256":final.id,"selected_alternative_id":None,
            "scope_completeness":"UNKNOWN","semantic_ast":"NOT_EVALUATED"}
