"""Composite structure hypotheses over a verified spatial graph.

No exclusive ownership, semantic parsing, or reference-conditioned rules.
"""
from collections import defaultdict
from dataclasses import dataclass, asdict
from .inventory import hash_native
from .spatial_graph import build_verified, verify_graph


@dataclass(frozen=True)
class Hypothesis:
    id: str
    kind: str
    roles: tuple
    supporting_edges: tuple
    primitive_refs: tuple
    bbox: tuple


@dataclass(frozen=True)
class StructureGraph:
    version: str
    graph_sha256: str
    hypotheses: tuple
    shared_node_index: tuple
    unused_nodes: tuple


def compose(graph):
    """Enumerate all single-run script and stroke configurations.

    Shared nodes indicate competing or potentially nested interpretations,
    not a resolved conflict. Input graph must already be verified.
    """
    nodes={n.id:n for n in graph.nodes}
    if len(nodes)!=len(graph.nodes):
        raise ValueError("Duplicate node")
    edges={(e.kind,e.source,e.target):e for e in graph.edges}
    if len(edges)!=len(graph.edges):
        raise ValueError("Duplicate edge")
    upper,lower,above,below=(defaultdict(list) for _ in range(4))
    raw=[]
    def emit(kind,roles,support):
        ids=[n for _,n in roles]
        if len(set(ids))!=len(ids) or any(n not in nodes for n in ids):
            raise ValueError("Invalid structure membership")
        if any(k not in edges for k in support):
            raise ValueError("Missing edge evidence")
        members=[nodes[n] for n in ids]
        refs=tuple(sorted((n.kind,ref) for n in members for ref in n.refs))
        if len(set(refs))!=len(refs):
            raise ValueError("Duplicate primitive support")
        boxes=[n.bbox for n in members]
        bbox=(min(b[0] for b in boxes),min(b[1] for b in boxes),
              max(b[2] for b in boxes),max(b[3] for b in boxes))
        raw.append((kind,tuple(roles),tuple(sorted(support)),refs,bbox))
    for key in sorted(edges):
        kind,a,b=key
        if a not in nodes or b not in nodes:
            raise ValueError("Dangling edge")
        if kind in ("SUPERSCRIPT_HYPOTHESIS","SUBSCRIPT_HYPOTHESIS"):
            if nodes[a].kind!="SYMBOL_RUN" or nodes[b].kind!="SYMBOL_RUN":
                raise ValueError("Invalid script endpoints")
            target,role=(upper,"superscript") if kind.startswith("SUPER") else (lower,"subscript")
            target[a].append((b,key))
            emit("SCRIPT",(("base",a),(role,b)),(key,))
        elif kind in ("ABOVE_STROKE","BELOW_STROKE"):
            if nodes[a].kind!="SYMBOL_RUN" or nodes[b].kind!="HORIZONTAL_STROKE":
                raise ValueError("Invalid stroke endpoints")
            (above if kind=="ABOVE_STROKE" else below)[b].append((a,key))
    for base in sorted(upper.keys() & lower.keys()):
        for u,ue in upper[base]:
            for l,le in lower[base]:
                if u!=l:
                    emit("DUAL_SCRIPT",(("base",base),("superscript",u),("subscript",l)),(ue,le))
    for stroke in sorted(above.keys() & below.keys()):
        for u,ue in above[stroke]:
            for l,le in below[stroke]:
                if u!=l:
                    emit("FRACTION",(("numerator",u),("bar",stroke),("denominator",l)),(ue,le))
    hypotheses=tuple(Hypothesis("h:"+str(i),*v) for i,v in enumerate(sorted(raw)))
    index=defaultdict(list)
    for h in hypotheses:
        for _,node in h.roles:
            index[node].append(h.id)
    return StructureGraph("R1C-02",hash_native(asdict(graph)),hypotheses,
                          tuple((k,tuple(v)) for k,v in sorted(index.items()) if len(v)>1),
                          tuple(sorted(nodes.keys()-index.keys())))


def build_structure(detail,drawings,w,h):
    graph=build_verified(detail,drawings,w,h)
    return graph,compose(graph)


def verify_structure(structure,graph,detail,drawings,w,h):
    verify_graph(graph,detail,drawings,w,h)
    if structure!=compose(graph):
        raise ValueError("Composite structure drift")
    return True
