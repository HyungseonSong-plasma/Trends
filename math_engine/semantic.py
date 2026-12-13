"""Separate semantic expression contract and dimension-specific validation."""
from dataclasses import dataclass
from enum import StrEnum
from .source import require, unique, digest
from .layout import ParseForest

class ValidationStatus(StrEnum):
    PASS="PASS"
    FAIL="FAIL"
    UNKNOWN="UNKNOWN"
    NOT_EVALUATED="NOT_EVALUATED"
    NOT_APPLICABLE="NOT_APPLICABLE"

class ValidationLayer(StrEnum):
    EXTRACTION="EXTRACTION_FIDELITY"
    LOCALIZATION="LOCALIZATION"
    STRUCTURE="STRUCTURAL_VALIDATION"
    AST="AST_VALIDATION"
    SEMANTIC="SEMANTIC_VALIDATION"
    SCIENTIFIC="SCIENTIFIC_ASSESSMENT"

@dataclass(frozen=True)
class ValidationFinding:
    layer: ValidationLayer
    status: ValidationStatus
    method: str
    evidence: tuple[str,...]
    def __post_init__(self):
        require(isinstance(self.layer,ValidationLayer) and isinstance(self.status,ValidationStatus),"Invalid validation classification")
        require(bool(self.method),"Missing validation method")
        require(self.status not in (ValidationStatus.PASS,ValidationStatus.FAIL) or bool(self.evidence),"Missing validation evidence")

@dataclass(frozen=True)
class ValidationReport:
    target_id: str
    target_version: str
    validator: str
    findings: tuple[ValidationFinding,...]
    def __post_init__(self):
        require(bool(self.target_id and self.target_version and self.validator),"Missing validation provenance")
        require(set(f.layer for f in self.findings)==set(ValidationLayer) and unique(tuple(f.layer for f in self.findings)),"One explicit finding per validation layer required")

@dataclass(frozen=True)
class SemanticNode:
    node_id: str
    kind: str
    operands: tuple[str,...]
    layout_node_ids: tuple[str,...]
    operator_id: str | None = None
    symbol_id: str | None = None
    quantity_id: str | None = None
    def __post_init__(self):
        require(bool(self.node_id and self.kind and self.layout_node_ids),"Missing semantic provenance")
        require(unique(self.layout_node_ids),"Duplicate layout reference")

@dataclass(frozen=True)
class SemanticAST:
    forest_id: str
    alternative_id: str
    root_id: str
    nodes: tuple[SemanticNode,...]
    def validate(self,forest: ParseForest):
        require(self.forest_id==forest.id and forest.selected_alternative_id==self.alternative_id,"Unselected layout interpretation")
        alt=next(a for a in forest.alternatives if a.alternative_id==self.alternative_id)
        layouts={n.node_id for n in alt.nodes}
        ids=tuple(n.node_id for n in self.nodes)
        require(unique(ids) and self.root_id in ids,"Invalid AST identity")
        by_id={n.node_id:n for n in self.nodes}
        seen=set()
        active=set()
        def visit(k):
            require(k in by_id and k not in active and k not in seen,"Invalid AST tree ownership")
            active.add(k)
            n=by_id[k]
            require(set(n.layout_node_ids)<=layouts,"Unknown semantic layout provenance")
            for child in n.operands:
                visit(child)
            active.remove(k)
            seen.add(k)
        visit(self.root_id)
        require(seen==set(ids),"Unreachable AST node")
    @property
    def id(self):
        return digest(self)
