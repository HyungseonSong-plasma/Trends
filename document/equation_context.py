"""Opt-in context assessment of grouped equation hypotheses.

Context is evidence for abstention, not a proof of object classification.
"""
from dataclasses import dataclass,replace
import re
from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence
from document.equation_detector import _lines,_intersection,_compact_math,_LABEL
from document.equation_grouping import GroupedEquationCandidate,_page
from document.native_geometry import valid_bbox

VERSION='0.3.0-experimental'
_CAPTION_ANCHOR=re.compile(r'^\s*(fig(?:ure)?\.?|table)\s+(?:\d+[a-z]?|[IVXLCDM]+)[.:](?:\s|$)',re.I)
_NUMERIC=re.compile(r'[+\-−]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d+)?')


@dataclass(frozen=True)
class ContextAbstention:
    raw_run_id: str
    structure_run_id: str
    page: int
    raw_sha256: str
    detail_sha256: str
    record_sha256: str
    reason: str
    line_refs: tuple[tuple[int,int],...]
    evidence_line_refs: tuple[tuple[int,int],...]
    competing_labels: tuple[str,...]
    disposition: str
    raw_block_ordinals: tuple[int,...]
    semantic_region_indices: tuple[int,...]
    status: str='ABSTAINED'


@dataclass(frozen=True)
class EquationContextReport:
    candidates: tuple[GroupedEquationCandidate,...]
    abstentions: tuple[ContextAbstention,...]
    version: str=VERSION


def _height(l):
    return l.bbox[3]-l.bbox[1]


def _center_y(l):
    return (l.bbox[1]+l.bbox[3])/2


def _math_line(l):
    match=_LABEL.search(l.text)
    return _compact_math(l.text[:match.start()] if match else l.text)


def _table_rows(lines,anchor):
    # Only rows inside an explicit caption's horizontal extent; repeated
    # disjoint numeric neighbor alignment, not merely the presence of math.
    rows=[]
    for body in lines:
        if not _math_line(body):
            continue
        h=max(_height(anchor),_height(body))
        if not (0<=body.bbox[1]-anchor.bbox[3]<=8*h and
                anchor.bbox[0]<=body.bbox[0]<body.bbox[2]<=anchor.bbox[2]):
            continue
        neighbors=[n for n in lines if _NUMERIC.fullmatch(n.text.strip()) and
                   body.bbox[2]<=n.bbox[0]<n.bbox[2]<=anchor.bbox[2] and
                   abs(_center_y(n)-_center_y(body))<=0.35*min(_height(body),_height(n))]
        if len(neighbors)==1:
            rows.append((body,neighbors[0]))
    rows.sort(key=lambda row:(_center_y(row[0]),row[0].ref))
    # A pair of consecutive rows supplies the minimum independent row
    # evidence. Do not infer a bounding box spanning unrelated nearby text.
    for (a,n),(b,m) in zip(rows,rows[1:]):
        h=max(_height(a),_height(b))
        if (n.ref!=m.ref and 0<=b.bbox[1]-a.bbox[3]<=1.5*h and
            abs(a.bbox[0]-b.bbox[0])<=0.5*h and abs(n.bbox[0]-m.bbox[0])<=0.5*h):
            refs=(anchor.ref,a.ref,n.ref,b.ref,m.ref)
            yield a.ref,refs
            yield b.ref,refs


def _context(lines,raw,record):
    reasons={}
    def mark(ref,reason,refs=(),raw_ids=(),region_ids=()):
        reasons.setdefault(ref,set()).add((reason,tuple(refs),tuple(raw_ids),tuple(region_ids)))
    first={}
    for l in lines:
        if l.ref[0] not in first or l.ref[1]<first[l.ref[0]].ref[1]:
            first[l.ref[0]]=l
    for l in lines:
        anchor=first[l.ref[0]]
        if anchor.ref[1]==0 and _CAPTION_ANCHOR.match(anchor.text):
            mark(l.ref,'CAPTION_BLOCK_CONTEXT',(anchor.ref,))
        for i,r in enumerate(record['semantic']['regions']):
            if r['kind'] in ('table','figure') and valid_bbox(r['bbox']) and _intersection(l.bbox,r['bbox'])>0:
                mark(l.ref,'SEMANTIC_REGION_CONTEXT',region_ids=(i,))
        for b in raw.blocks:
            if b.kind=='raster_image' and valid_bbox(b.bbox) and _intersection(l.bbox,b.bbox)>0:
                mark(l.ref,'RASTER_CONTEXT',raw_ids=(b.ordinal,))
    for anchor in lines:
        match=_CAPTION_ANCHOR.match(anchor.text)
        if match and match[1].casefold()=='table':
            for ref,refs in _table_rows(lines,anchor):
                mark(ref,'ALIGNED_TABLE_ROWS',refs)
    return reasons


def assess_grouped_equations(document: StructuredDocument,raw_pages: tuple[Page,...],
                             configuration: dict,evidence: Evidence) -> EquationContextReport:
    return _assess_verified(document,raw_pages,evidence.verify(document,raw_pages,configuration,_snapshot=True))


def _assess_verified(document,raw_pages,snapshot):
    accepted=[];abstained=[]
    for raw,record,sha in zip(raw_pages,snapshot.pages,snapshot.manifest['page_sha256'],strict=True):
        def note(reason,refs,evidence_refs=(),labels=(),*,disposition='GROUPING_ABSTENTION',raw_ids=(),region_ids=()):
            abstained.append(ContextAbstention(document.raw_run_id,document.structure_run_id,raw.number,
                record['raw_sha256'],record['detail_sha256'],sha,reason,tuple(refs),tuple(evidence_refs),tuple(labels),disposition,tuple(raw_ids),tuple(region_ids),
                'OBSERVED' if disposition=='CONTEXT_OBSERVATION' else 'ABSTAINED'))
        if raw.geometry.rotation!=0:
            note('UNSUPPORTED_ROTATION',(),disposition='PAGE_ABSTENTION')
            continue
        x0,y0,x1,y1=raw.geometry.cropbox
        lines=tuple(_lines(record['detail'],x1-x0,y1-y0))
        diagnostics=[]
        candidates=_page(document,raw,record,sha,lines=lines,diagnostics=diagnostics)
        for reason,refs,options,labels in diagnostics:
            note(reason,refs,options,labels)
        context=_context(lines,raw,record)
        for line in lines:
            # Keep context observations even if the C detector suppressed the
            # line (e.g. known semantic region or a caption prefix).
            if _math_line(line) or _CAPTION_ANCHOR.match(line.text):
                for reason,refs,raw_ids,region_ids in sorted(context.get(line.ref,())):
                    note(reason,(line.ref,),refs,disposition='CONTEXT_OBSERVATION',raw_ids=raw_ids,region_ids=region_ids)
        for o in candidates:
            hits=sorted({hit for p in o.parts for hit in context.get(p.line_ref,())})
            if hits:
                for reason,refs,raw_ids,region_ids in hits:
                    note(reason,tuple(p.line_ref for p in o.parts),refs,disposition='CANDIDATE_ABSTENTION',raw_ids=raw_ids,region_ids=region_ids)
            else:
                accepted.append(replace(o,version=VERSION))
    return EquationContextReport(tuple(accepted),tuple(dict.fromkeys(abstained)))
