"""Direct typed forest packing, without global combination enumeration."""
from collections import defaultdict
from .source import require,digest
from .forest_composition import leaves
from .packed_forest import factors
from .layout import ParseForest

def pack_typed(graph,forest):
    forest.validate(graph)
    require(forest.selected_alternative_id is None,"Selected layout not permitted")
    trees={}
    origins=defaultdict(set)
    node_origins=defaultdict(set)
    original=[]
    for alt in forest.alternatives:
        by={n.node_id:n for n in alt.nodes}
        def walk(i):
            if i.source is not None:return ("LEAF",i.source.local_id)
            n=by[i.node_id]
            t=("NODE",n.kind,tuple(sorted((s.name,tuple(walk(v) for v in s.items)) for s in n.slots)))
            node_origins[digest(t)].add((alt.alternative_id,n.node_id,n.relation_ids))
            return t
        keys=[]
        for i in alt.roots:
            t=walk(i);k=digest(t)
            require(k not in trees or trees[k]==t,"Topology hash collision")
            trees[k]=t
            origins[k].add(alt.alternative_id)
            keys.append(k)
        occupied=set()
        for k in keys:
            m=leaves(trees[k])
            require(not occupied&m,"Original root overlap")
            occupied.update(m)
        original.append((alt.alternative_id,tuple(sorted(keys))))
    f=factors(trees)
    roster=[k for c in f["components"] for k in c["roots"]]
    require(len(roster)==len(set(roster)) and set(roster)==set(trees),"Factor partition drift")
    for c in f["components"]:
        for choice in c["choices"]:
            require(set(choice)<=set(c["roots"]),"Foreign local choice")
            occupied=set()
            for k in choice:
                m=leaves(trees[k])
                require(not occupied&m,"Local choice overlap")
                occupied.update(m)
            require(all(occupied&leaves(trees[k]) for k in set(c["roots"])-set(choice)),"Nonmaximal local choice")
    return {"forest_id":forest.id,"graph_id":graph.id,"source_leaves":len(forest.universe),
            "roots":tuple((k,trees[k],tuple(sorted(origins[k]))) for k in sorted(trees)),
            "node_provenance":tuple((k,tuple(sorted(node_origins[k]))) for k in sorted(node_origins)),
            "original_root_sets":tuple(original),"factors":f,"selection":"NONE","scope_completeness":"UNKNOWN"}

def append_alternatives(graph,forest,delta,expected_id):
    require(forest.selected_alternative_id is None,"Unexpected selection")
    result=ParseForest(graph.id,forest.universe,forest.alternatives+tuple(delta))
    result.validate(graph)
    require(result.id==expected_id and result.alternatives[:len(forest.alternatives)]==forest.alternatives,"Delta forest drift")
    return result
