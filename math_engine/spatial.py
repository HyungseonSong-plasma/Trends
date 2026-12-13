"""Spatial hypotheses are evidence, not accepted mathematical relationships."""
from dataclasses import dataclass
from .source import SourceRef, PageIR, EvidenceStatus, require, unique, digest

@dataclass(frozen=True)
class SpatialRelation:
    relation_id: str
    kind: str
    sources: tuple[SourceRef,...]
    targets: tuple[SourceRef,...]
    evidence: tuple[str,...]
    status: EvidenceStatus
    def __post_init__(self):
        require(bool(self.relation_id and self.kind and self.sources and self.targets and self.evidence),"Empty relation")
        require(unique(self.sources) and unique(self.targets) and not set(self.sources)&set(self.targets),"Invalid relation endpoints")
        require(isinstance(self.status,EvidenceStatus),"Invalid relation status")

@dataclass(frozen=True)
class AlternativeGroup:
    group_id: str
    relation_ids: tuple[str,...]
    def __post_init__(self):
        require(bool(self.group_id) and len(self.relation_ids)>=2 and unique(self.relation_ids),"Invalid alternatives")

@dataclass(frozen=True)
class SpatialGraph:
    page_ir_id: str
    nodes: tuple[SourceRef,...]
    relations: tuple[SpatialRelation,...]
    alternatives: tuple[AlternativeGroup,...]
    def validate(self,page: PageIR):
        require(self.page_ir_id==page.id,"Graph page mismatch")
        require(unique(self.nodes) and set(self.nodes)==page.layout_refs,"Graph source roster mismatch")
        ids=tuple(r.relation_id for r in self.relations)
        require(unique(ids),"Duplicate relation")
        require(all(set(r.sources+r.targets)<=set(self.nodes) for r in self.relations),"Unknown relation endpoint")
        require(unique(tuple(a.group_id for a in self.alternatives)),"Duplicate alternative group")
        require(all(set(a.relation_ids)<=set(ids) for a in self.alternatives),"Unknown alternative relation")
    @property
    def id(self):
        return digest(self)
