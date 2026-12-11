"""Opt-in grouped hypotheses. Local geometry is not proven column segmentation."""
from collections import Counter
from dataclasses import dataclass
from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence
from document.equations import Glyph
from document.native_geometry import BBox, bounding_union, valid_bbox
from document.equation_detector import (_lines,_compact_math,_isolated,_intersection,
    _LABEL,_WORD,_FUNCTIONS,_MARKERS,_CAPTION)

VERSION='0.2.0-experimental'
_OPEN=frozenset('+-−×÷*/=+')
_CONT=frozenset('+-−×÷*/')


@dataclass(frozen=True)
class EquationLinePart:
    line_ref: tuple[int,int]
    role: str
    text: str
    glyphs: tuple[Glyph,...]
    bbox: BBox
    raw_ordinal_options: tuple[int,...]


@dataclass(frozen=True)
class GroupedEquationCandidate:
    raw_run_id: str
    structure_run_id: str
    page: int
    raw_sha256: str
    detail_sha256: str
    record_sha256: str
    parts: tuple[EquationLinePart,...]
    bbox: BBox
    label: str | None
    reason: str
    status: str='PROVISIONAL'
    version: str=VERSION


def _height(l):
    return l.bbox[3]-l.bbox[1]


def _open(l):
    return l.text.rstrip()[-1:] in _OPEN


def _continuation(l):
    t=l.text.strip()
    return (bool(t) and not _LABEL.search(t) and not _CAPTION.match(t)
            and not any(c in _MARKERS for c in t)
            and any(c in _CONT for c in t)
            and all(w.casefold() in _FUNCTIONS for w in _WORD.findall(t)))


def _horizontal_overlap(a,b):
    return max(0,min(a.bbox[2],b.bbox[2])-max(a.bbox[0],b.bbox[0]))


def _next_options(last,eligible,all_lines):
    options=[]
    for l in eligible:
        if not _continuation(l):
            continue
        h=max(_height(last),_height(l))
        gap=l.bbox[1]-last.bbox[3]
        overlap=_horizontal_overlap(last,l)
        if not (0<=gap<=1.5*h and overlap>=0.5*min(last.bbox[2]-last.bbox[0],l.bbox[2]-l.bbox[0])):
            continue
        # Reject an intervening line in the common horizontal region.
        left=max(last.bbox[0],l.bbox[0]);right=min(last.bbox[2],l.bbox[2])
        if any(x.ref not in (last.ref,l.ref) and
               last.bbox[3]<(x.bbox[1]+x.bbox[3])/2<l.bbox[1] and
               min(right,x.bbox[2])>max(left,x.bbox[0]) for x in all_lines):
            continue
        options.append(l)
    return options


def _label_near(body,label):
    h=max(_height(body),_height(label))
    gap=label.bbox[0]-body.bbox[2]
    vertical=abs((label.bbox[1]+label.bbox[3]-body.bbox[1]-body.bbox[3])/2)
    return 0<=gap<=6*h and vertical<=0.75*h


def _page(document,raw,record,sha,*,lines=None,diagnostics=None):
    def note(reason,chain,options=()):
        if diagnostics is not None:
            diagnostics.append((reason,tuple(l.ref for l in chain),tuple(l.ref for l in options),
                                tuple(_LABEL.fullmatch(l.text.strip())[1] for l in options if _LABEL.fullmatch(l.text.strip()))))
    if raw.geometry.rotation!=0:
        return ()
    x0,y0,x1,y1=raw.geometry.cropbox
    if lines is None:
        lines=tuple(_lines(record['detail'],x1-x0,y1-y0))
    regions=[r for r in record['semantic']['regions'] if r['kind'] in ('table','figure')]
    eligible=tuple(l for l in lines if not any(valid_bbox(r['bbox']) and _intersection(l.bbox,r['bbox'])>0 for r in regions))
    labels=[l for l in eligible if _LABEL.fullmatch(l.text.strip())]
    fixed=[];chains=[]
    for l in eligible:
        label=_LABEL.search(l.text)
        body=l.text[:label.start()] if label else l.text
        if not _compact_math(body):
            continue
        if label:
            fixed.append(((l,),None,label[1],'same_line_numbered_math'))
            continue
        chain=[l]
        while _open(chain[-1]):
            options=_next_options(chain[-1],eligible,lines)
            if len(options)!=1:
                break
            chain.append(options[0])
        if _open(chain[-1]):
            note('INCOMPLETE_CHAIN',chain,options)
            continue
        chains.append(tuple(chain))
    # Count all plausible connections, not just the closest label. Shared
    # body lines or labels suppress the whole competing proposal.
    links=[tuple(l for l in labels if _label_near(chain[-1],l)) for chain in chains]
    label_use=Counter(l.ref for options in links for l in options)
    line_use=Counter(l.ref for chain in chains for l in chain)
    proposals=list(fixed)
    for chain,options in zip(chains,links,strict=True):
        if any(line_use[l.ref]!=1 for l in chain):
            note('SHARED_BODY',chain,options)
            continue
        if len(options)>1:
            note('COMPETING_LABELS',chain,options)
        elif len(options)==1 and label_use[options[0].ref]!=1:
            note('SHARED_LABEL',chain,options)
        if len(options)==1 and label_use[options[0].ref]==1:
            label=options[0]
            proposals.append((chain,label,_LABEL.fullmatch(label.text.strip())[1],
                              'detached_label' if len(chain)==1 else 'multiline_detached_label'))
        elif not options and len(chain)==1 and _isolated(chain[0],lines):
            proposals.append((chain,None,None,'isolated_unnumbered_math'))
    used=Counter(l.ref for chain,label,_,_ in proposals for l in (*chain,*((label,) if label else ())))
    out=[]
    for chain,label,value,reason in proposals:
        group=(*chain,*((label,) if label else ()))
        if any(used[l.ref]!=1 for l in group):
            note('SHARED_PROPOSAL',group)
            continue
        parts=tuple(EquationLinePart(l.ref,
            'LABEL' if l is label else 'BODY_WITH_LABEL' if reason=='same_line_numbered_math' else 'BODY',
            l.text,l.glyphs,l.bbox,tuple(sorted(b.ordinal for b in raw.blocks
                if b.kind=='text' and valid_bbox(b.bbox) and _intersection(b.bbox,l.bbox)>0))) for l in group)
        out.append(GroupedEquationCandidate(document.raw_run_id,document.structure_run_id,raw.number,
            record['raw_sha256'],record['detail_sha256'],sha,parts,bounding_union([p.bbox for p in parts]),value,reason))
    return tuple(sorted(out,key=lambda o:(o.bbox[1],o.bbox[0],o.parts[0].line_ref)))


def detect_grouped_equations(document: StructuredDocument, raw_pages: tuple[Page,...],
                             configuration: dict,evidence: Evidence) -> tuple[GroupedEquationCandidate,...]:
    """Experimental C entry point; default and B APIs are unchanged."""
    snapshot=evidence.verify(document,raw_pages,configuration,_snapshot=True)
    return tuple(o for raw,record,sha in zip(raw_pages,snapshot.pages,snapshot.manifest['page_sha256'],strict=True)
                 for o in _page(document,raw,record,sha))
