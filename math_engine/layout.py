"""Ordered recursive layout alternatives. No semantic operator inference."""
from dataclasses import dataclass
from .source import SourceRef, require, unique, digest
from .spatial import SpatialGraph

@dataclass(frozen=True)
class LayoutItem:
    node_id: str | None = None
    source: SourceRef | None = None
    def __post_init__(self):
        require((self.node_id is None)!=(self.source is None),"Exactly one node or source required")
        require(self.node_id is None or bool(self.node_id),"Empty node reference")

@dataclass(frozen=True)
class LayoutSlot:
    name: str
    items: tuple[LayoutItem,...]
    def __post_init__(self):
        require(bool(self.name and self.items),"Empty layout slot")

@dataclass(frozen=True)
class LayoutNode:
    node_id: str
    kind: str
    slots: tuple[LayoutSlot,...]
    relation_ids: tuple[str,...] = ()
    def __post_init__(self):
        require(bool(self.node_id and self.kind and self.slots),"Empty layout node")
        require(unique(tuple(s.name for s in self.slots)) and unique(self.relation_ids),"Duplicate slot or evidence")

@dataclass(frozen=True)
class LayoutAlternative:
    alternative_id: str
    nodes: tuple[LayoutNode,...]
    roots: tuple[LayoutItem,...]
    residual: tuple[SourceRef,...]
    evidence: tuple[str,...]
    def validate(self,universe,relation_ids):
        require(bool(self.alternative_id and self.evidence),"Missing alternative identity/evidence")
        require(unique(tuple(n.node_id for n in self.nodes)),"Duplicate layout node")
        by_id={n.node_id:n for n in self.nodes}
        visited=set()
        visiting=set()
        leaves=[]
        def walk(item):
            if item.source is not None:
                leaves.append(item.source)
                return
            k=item.node_id
            require(k in by_id and k not in visiting and k not in visited,"Missing, cyclic or shared layout node")
            visiting.add(k)
            n=by_id[k]
            require(set(n.relation_ids)<=relation_ids,"Unknown layout relation")
            for s in n.slots:
                for child in s.items:
                    walk(child)
            visiting.remove(k)
            visited.add(k)
        for root in self.roots:
            walk(root)
        require(visited==set(by_id),"Unreachable layout node")
        all_refs=tuple(leaves)+self.residual
        require(unique(all_refs) and set(all_refs)==set(universe),"Missing, duplicated or foreign layout evidence")

@dataclass(frozen=True)
class ParseForest:
    graph_id: str
    universe: tuple[SourceRef,...]
    alternatives: tuple[LayoutAlternative,...]
    selected_alternative_id: str | None = None
    def validate(self,graph: SpatialGraph):
        require(self.graph_id==graph.id,"Forest graph mismatch")
        require(bool(self.universe) and unique(self.universe) and set(self.universe)<=set(graph.nodes),"Invalid expression universe")
        ids=tuple(a.alternative_id for a in self.alternatives)
        require(bool(ids) and unique(ids),"Missing or duplicate parse alternatives")
        require(self.selected_alternative_id is None or self.selected_alternative_id in ids,"Unknown selected alternative")
        for a in self.alternatives:
            a.validate(self.universe,{r.relation_id for r in graph.relations})
    @property
    def id(self):
        return digest(self)
