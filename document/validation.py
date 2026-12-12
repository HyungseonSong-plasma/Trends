"""Structural validity is not extraction fidelity or scientific validity."""
from dataclasses import dataclass
from math import isfinite
from typing import Iterable
from core.contracts import Page
from .contracts import DOCUMENT_CONTRACT_VERSION, DocumentObject, ObjectType, SourceLocation, StructuredDocument

@dataclass(frozen=True)
class ValidationIssue:
    code: str
    severity: str
    message: str
    object_id: str | None = None


def validate_structure(document: StructuredDocument, pages: Iterable[Page]) -> tuple[ValidationIssue, ...]:
    issues = []
    def issue(code, message, obj=None, severity='ERROR'):
        issues.append(ValidationIssue(code, severity, message, obj))
    page_map = {}
    for p in pages:
        if type(p.number) is not int or p.number < 1 or p.number in page_map:
            issue('PAGE_IDENTITY','Duplicate or invalid raw page identity')
        if any(type(b.ordinal) is not int or b.ordinal < 0 for b in p.blocks) or len({b.ordinal for b in p.blocks}) != len(p.blocks):
            issue('RAW_IDENTITY','Duplicate or invalid raw block identity')
        page_map[p.number] = p
    ordinals = {n: {b.ordinal for b in p.blocks} for n,p in page_map.items()}
    def identifier(x): return isinstance(x, str) and bool(x.strip())
    if not isinstance(document, StructuredDocument):
        return (ValidationIssue('CONTRACT','ERROR','Expected StructuredDocument'),)
    if not identifier(document.structure_run_id) or not identifier(document.raw_run_id) or document.contract_version != DOCUMENT_CONTRACT_VERSION:
        issue('CONTRACT','Invalid run IDs or contract version')
    if not isinstance(document.objects, tuple):
        issue('CONTRACT','Objects must be a tuple'); return tuple(issues)
    objects = {}; siblings = set()
    for obj in document.objects:
        if not isinstance(obj, DocumentObject) or not identifier(obj.object_id):
            issue('CONTRACT','Invalid object or identifier'); continue
        oid = obj.object_id
        if oid in objects: issue('DUPLICATE_ID','Repeated object ID',oid)
        objects[oid] = obj
        if not isinstance(obj.kind,ObjectType): issue('TYPE','Invalid ObjectType',oid)
        if obj.parent_id is not None and not identifier(obj.parent_id): issue('PARENT','Invalid parent identifier',oid)
        elif type(obj.ordinal) is not int or obj.ordinal < 0: issue('ORDER','Invalid ordinal',oid)
        else:
            key=(obj.parent_id,obj.ordinal)
            if key in siblings: issue('ORDER','Duplicate sibling ordinal',oid)
            siblings.add(key)
        if any(v is not None and not isinstance(v,str) for v in (obj.label,obj.text)):
            issue('CONTRACT','Text and label must be strings or None',oid)
        if not isinstance(obj.locations,tuple) or not obj.locations:
            issue('LOCATION','At least one source location is required',oid); continue
        for loc in obj.locations:
            if not isinstance(loc,SourceLocation) or type(loc.page) is not int or loc.page not in page_map:
                issue('PAGE','Invalid source page',oid); continue
            box=loc.bbox
            if not isinstance(box,tuple) or len(box)!=4 or any(type(v) not in (float,int) or not isfinite(v) for v in box):
                issue('BBOX','Expected four finite coordinates',oid)
            else:
                x0,y0,x1,y1=box
                g=page_map[loc.page].geometry; w=g.cropbox[2]-g.cropbox[0]; h=g.cropbox[3]-g.cropbox[1]
                if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h): issue('BBOX','Region outside unrotated crop bounds or empty',oid)
            if not isinstance(loc.block_ordinals,tuple) or any(type(v) is not int or v not in ordinals[loc.page] for v in loc.block_ordinals):
                issue('RAW_REFERENCE','Unknown raw block ordinal',oid)
        if obj.kind is ObjectType.UNKNOWN: issue('UNCLASSIFIED','Object type not confidently recognized',oid,'WARNING')
    for oid,obj in objects.items():
        if isinstance(obj.parent_id,str) and obj.parent_id not in objects: issue('PARENT','Parent not found',oid)
    # Iterative traversal avoids recursion depth limits on nested documents.
    done=set()
    for oid in objects:
        path=set(); cur=oid
        while isinstance(cur,str) and cur in objects and cur not in done:
            if cur in path:
                issue('CYCLE','Cyclic hierarchy',cur); break
            path.add(cur); cur=objects[cur].parent_id
        done.update(path)
    return tuple(issues)
