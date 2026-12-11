"""Review-only header, unit and row-group hypotheses; preserve completed body."""
from collections import Counter
from dataclasses import dataclass
from statistics import median
import re
from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence
from document.native_geometry import valid_bbox,bounding_union
from document.region_evidence import _page,_area
from document.region_association import associate
from document.table_reconstruction import _reconstruct
from document.table_completion import complete,CompletionReport
from document.tables import TableCell,_native,_cells

VERSION='0.1.0-experimental'
_UNIT_SUFFIX=re.compile(r'\(([^()]+)\)\s*$')

@dataclass(frozen=True)
class HeaderHypothesis:
    piece:TableCell
    columns:tuple[int,int]
    unit_literal:str|None
    unit_glyph_refs:tuple[tuple[int,int,int,int],...]
    status:str='INFERRED_SPAN'

@dataclass(frozen=True)
class GroupHypothesis:
    piece:TableCell
    rows:tuple[int,int]
    status:str='INFERRED_RANGE'

@dataclass(frozen=True)
class TableStructureReport:
    completion:CompletionReport
    headers:tuple[HeaderHypothesis,...]
    groups:tuple[GroupHypothesis,...]
    unresolved:tuple[tuple[int,int,int],...]
    structure_bbox:tuple[float,float,float,float]
    status:str='REVIEW_ONLY'
    version:str=VERSION

def _cy(b):return (b[1]+b[3])/2

def _header_options(anchors,starts,h,pieces):
    first=anchors[0][1];aligned=[]
    for p in pieces:
        b=p.bbox
        if not (0<=first-b[3]<=5*h):continue
        cols=[i for i,x in enumerate(starts) if abs(b[0]-x)<=h/2]
        if len(cols)==1:aligned.append((cols[0],p))
    if len(aligned)<2:return ()
    if len({p.fragment[0] for _,p in aligned})!=1:return ()
    if max(_cy(p.bbox) for _,p in aligned)-min(_cy(p.bbox) for _,p in aligned)>h/2:return ()
    aligned.sort(key=lambda a:a[0]);indices=[i for i,_ in aligned]
    if indices[0]!=0 or len(indices)!=len(set(indices)):return ()
    # Refuse other text on the proposed header band, or crossing the next start.
    selected={p.fragment for _,p in aligned}
    if any(p.fragment not in selected and any(abs(_cy(p.bbox)-_cy(q.bbox))<=h/2 for _,q in aligned) for p in pieces):return ()
    ends=indices[1:]+[len(starts)]
    if any(end<len(starts) and p.bbox[2]>starts[end]-h/2 for (_,p),end in zip(aligned,ends)):return ()
    return tuple((p,(i,end)) for (i,p),end in zip(aligned,ends))

def _unit(p,detail):
    m=_UNIT_SUFFIX.search(p.native_text)
    if not m:return None,()
    start,end=m.span(1);offset=0;refs=[]
    for ref in p.glyph_refs:
        bi,li,si,ci=ref
        c=detail['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]['c']
        right=offset+len(c)
        if offset<end and right>start:
            if offset<start or right>end:return None,()
            refs.append(ref)
        offset=right
    return (m[1],tuple(refs)) if refs and offset==len(p.native_text) else (None,())

def _group_options(anchor_pieces,starts,h,pieces,italic):
    if len(starts)<2:return ()
    proposed=[]
    for p in pieces:
        b=p.bbox
        if p.fragment not in italic or abs(b[0]-starts[0])>2*h or b[2]<=starts[1]:continue
        if any(min(b[3],a.bbox[3])>max(b[1],a.bbox[1]) for a in anchor_pieces):continue
        if any(q.fragment!=p.fragment and abs(_cy(q.bbox)-_cy(b))<=h/2 for q in pieces):continue
        targets=[i for i,a in enumerate(anchor_pieces) if a.fragment[0]==p.fragment[0] and a.fragment[1]==p.fragment[1]+1 and
                 0<=a.bbox[1]-b[3]<=2*h]
        if len(targets)==1:proposed.append((targets[0],p))
    proposed.sort(key=lambda x:x[0])
    indices=[i for i,_ in proposed]
    if not indices or indices[0]!=0 or len(indices)!=len(set(indices)):return ()
    selected={p.fragment for _,p in proposed}
    if any(p.fragment not in selected and p.bbox[3]>=proposed[0][1].bbox[1] and p.bbox[1]<=anchor_pieces[-1].bbox[3] for p in pieces):return ()
    return tuple((p,(i,end)) for (i,p),end in zip(proposed,indices[1:]+[len(anchor_pieces)]))

def structure(completion,record,excluded=()):
    t=completion.baseline
    fragments={tuple(f['source']):tuple(f['bbox']) for f in record['fragments']}
    body=[p for r in t.rows for c in r.cells for p in c.pieces]+[a.piece for a in completion.additions]
    used={g for p in body for g in p.glyph_refs}
    anchor_pieces=[r.cells[0].pieces[0] for r in t.rows]
    anchors=[a.bbox for a in anchor_pieces]
    h=median(b[3]-b[1] for b in anchors)
    starts=[median(r.cells[i].pieces[0].bbox[0] for r in t.rows) for i in range(len(t.rows[0].cells))]
    lines,invalid=_native(record['detail']);invalid_lines={g[:2] for g in invalid}
    residual=tuple(d.fragment for d in completion.ledger if d.disposition=='UNRESOLVED_IN_ENVELOPE')
    pieces=[];italic=set()
    for ref in residual:
        b=fragments[ref]
        if not valid_bbox(b) or ref[:2] in invalid_lines or any(_area(b,x)>0 for x in excluded):continue
        _,ps,_=_cells({'rows':((ref,),)},fragments,lines);p=ps[0]
        if not p.native_text.strip() or not p.glyph_refs or len(p.glyph_refs)!=len(set(p.glyph_refs)) or used.intersection(p.glyph_refs):continue
        pieces.append(p)
        spans=record['detail']['blocks'][ref[0]]['lines'][ref[1]]['spans']
        if spans and all(s.get('flags',0)&2 for s in spans):italic.add(ref)
    counts=Counter(g for p in pieces for g in p.glyph_refs)
    # Reject the whole metadata hypothesis if any residual was not safely
    # mapped, or source pieces compete. Do not silently skip a possible group.
    if (completion.status!='REVIEW_ONLY' or len(pieces)!=len(residual) or
        any(n>1 for n in counts.values()) or any(b-a<=h for a,b in zip(starts,starts[1:]))):
        headers=();groups=()
    else:
        headers=tuple(HeaderHypothesis(p,cols,*_unit(p,record['detail'])) for p,cols in _header_options(anchors,starts,h,pieces))
        hr={x.piece.fragment for x in headers}
        groups=tuple(GroupHypothesis(p,rows) for p,rows in _group_options(anchor_pieces,starts,h,[p for p in pieces if p.fragment not in hr],italic))
    selected={x.piece.fragment for x in (*headers,*groups)}
    unresolved=tuple(r for r in residual if r not in selected)
    box=bounding_union([completion.body_bbox]+[x.piece.bbox for x in (*headers,*groups)])
    return TableStructureReport(completion,headers,groups,unresolved,box)

def inspect_table_structure(document:StructuredDocument,raw_pages:tuple[Page,...],configuration:dict,evidence:Evidence):
    return _inspect_verified(document,raw_pages,evidence.verify(document,raw_pages,configuration,_snapshot=True))

def _inspect_verified(document,raw_pages,snap):
    out=[]
    for raw,record,sha in zip(raw_pages,snap.pages,snap.manifest['page_sha256'],strict=True):
        if raw.geometry.rotation!=0:continue
        view=_page(document,raw,record,sha)
        for a in associate(view):
            if a.disposition!='PROPOSE':continue
            baseline=_reconstruct(document,raw,record,sha,view,a)
            excluded=[r.bbox for r in view.observations if r.layer=='SEMANTIC_REGION' and r.kind in ('table','figure')
                      and r.index!=a.anchor_index and r.geometry_status=='VALID']
            out.append(structure(complete(baseline,record,excluded),record,excluded))
    return tuple(out)
