"""Admission contract for a future semantic interpreter, not a selector."""
from dataclasses import dataclass
from .source import require,is_sha
from .semantic import ValidationReport,ValidationLayer,ValidationStatus
from .layout import ParseForest

@dataclass(frozen=True)
class LayoutAdmission:
    forest_id: str
    alternative_id: str
    scope_status: ValidationStatus
    ambiguity_status: ValidationStatus
    operator_scope_status: ValidationStatus
    scope_evidence: tuple[str,...]
    ambiguity_evidence: tuple[str,...]
    operator_evidence: tuple[str,...]
    excluded_residual_ids: tuple[str,...]
    residual_evidence: tuple[str,...]
    independent_review_attestation: str | None
    review: ValidationReport

def admission_reasons(forest:ParseForest,claim:LayoutAdmission|None):
    reasons=[]
    if forest.selected_alternative_id is None:
        reasons.append("NO_EXPLICIT_SELECTION")
    if claim is None:
        return tuple(reasons+["NO_SCOPE_ASSESSMENT","NO_INDEPENDENT_STRUCTURAL_REVIEW","NO_AMBIGUITY_RESOLUTION","NO_OPERATOR_SCOPE_ASSESSMENT"])
    if claim.forest_id!=forest.id or claim.alternative_id!=forest.selected_alternative_id:
        reasons.append("ASSESSMENT_TARGET_MISMATCH")
    if claim.scope_status!=ValidationStatus.PASS or not claim.scope_evidence:
        reasons.append("SCOPE_NOT_ESTABLISHED")
    if claim.ambiguity_status!=ValidationStatus.PASS or not claim.ambiguity_evidence:
        reasons.append("AMBIGUITY_NOT_RESOLVED")
    if claim.operator_scope_status not in (ValidationStatus.PASS,ValidationStatus.NOT_APPLICABLE) or not claim.operator_evidence:
        reasons.append("OPERATOR_SCOPE_NOT_ESTABLISHED")
    alt=next((a for a in forest.alternatives if a.alternative_id==forest.selected_alternative_id),None)
    if alt is None or not alt.roots:
        reasons.append("NO_STRUCTURED_LAYOUT")
    elif (len(claim.excluded_residual_ids)!=len(set(claim.excluded_residual_ids)) or set(claim.excluded_residual_ids)!={r.local_id for r in alt.residual} or (alt.residual and not claim.residual_evidence)):
        reasons.append("RESIDUAL_ACCOUNTING_NOT_ESTABLISHED")
    structural=next((f for f in claim.review.findings if f.layer==ValidationLayer.STRUCTURE),None)
    if (claim.review.target_id!=forest.id or not claim.review.target_version or not claim.independent_review_attestation or structural is None or structural.status!=ValidationStatus.PASS or not structural.evidence):
        reasons.append("INDEPENDENT_STRUCTURAL_REVIEW_NOT_ESTABLISHED")
    return tuple(reasons)

def require_admission(forest,claim):
    reasons=admission_reasons(forest,claim)
    require(not reasons,"Semantic admission blocked: "+",".join(reasons))
