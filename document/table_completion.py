"""Review-only completion of source fragments; no text interpretation."""
from collections import Counter
from dataclasses import dataclass
from statistics import median
from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence
from document.native_geometry import valid_bbox,contains_bbox,bounding_union
from document.region_evidence import _page,_area
from document.region_association import associate
from document.table_reconstruction import TableReconstruction,_reconstruct
from document.tables import TableCell,_native,_cells

VERSION='0.1.0-experimental'
Ref=tuple[int,int,int]

@dataclass(frozen=True)
class FragmentDecision:
    fragment:Ref
    disposition:str
    options:tuple[tuple[int,int],...]
    outside_envelope:bool

@dataclass(frozen=True)
class CellAddition:
    row:int
    column:int
    piece:TableCell

@dataclass(frozen=True)
class CompletionReport:
    baseline:TableReconstruction
    additions:tuple[CellAddition,...]
    ledger:tuple[FragmentDecision,...]
    body_bbox:tuple[float,float,float,float]
    status:str='REVIEW_ONLY'
    version:str=VERSION

def _cy(b):return (b[1]+b[3])/2

def _options(rows,fragments,ref,excluded):
    b=fragments[ref]
    anchors=[row[0][0] for row in rows]
    h=median(fragments[r][3]-fragments[r][1] for r in anchors)
    starts=[median(fragments[row[i][0]][0] for row in rows) for i in range(len(rows[0]))]
    if not valid_bbox(b) or any(y-x<=h for x,y in zip(starts,starts[1:])):
        return ()
    if any(_area(b,x)>0 for x in excluded):return ()
    ri=[i for i,r in enumerate(anchors) if abs(_cy(b)-_cy(fragments[r]))<=0.6*h]
    if len(ri)!=1:return ()
    # Last column may extend to the right only by adjacency; all other
    # columns must contain the whole piece within stable start boundaries.
    cols=[i for i in range(1,len(starts)) if b[0]>=starts[i]-h/2 and
          (i==len(starts)-1 or b[2]<=starts[i+1]-h/2)]
    if len(cols)!=1:return ()
    i,j=ri[0],cols[0]
    for r in rows[i][j]:
        a=fragments[r]
        if r[0]==ref[0] and abs(r[1]-ref[1])==1 and max(0,b[0]-a[2],a[0]-b[2])<=h/2:
            return ((i,j),)
    return ()

def complete(baseline,record,excluded=()):
    fragments={tuple(f['source']):tuple(f['bbox']) for f in record['fragments']}
    rows=tuple(tuple(tuple(p.fragment for p in cell.pieces) for cell in row.cells) for row in baseline.rows)
    original={p.fragment:(i,j) for i,row in enumerate(baseline.rows) for j,cell in enumerate(row.cells) for p in cell.pieces}
    used={g for row in baseline.rows for cell in row.cells for p in cell.pieces for g in p.glyph_refs}
    lines,invalid=_native(record['detail']);invalid_lines={g[:2] for g in invalid}
    ledger=[];proposals=[]
    for ref,b in sorted(fragments.items()):
        outside=not contains_bbox(baseline.envelope,b)
        if ref in original:
            ledger.append(FragmentDecision(ref,'BASELINE',(original[ref],),outside));continue
        options=_options(rows,fragments,ref,excluded)
        if not options:
            ledger.append(FragmentDecision(ref,'UNRESOLVED_IN_ENVELOPE' if not outside else 'UNASSIGNED_OUTSIDE_ENVELOPE',(),outside));continue
        _,pieces,_=_cells({'rows':((ref,),)},fragments,lines)
        p=pieces[0]
        if ref[:2] in invalid_lines or not p.native_text.strip() or not p.glyph_refs or len(p.glyph_refs)!=len(set(p.glyph_refs)) or used.intersection(p.glyph_refs):
            ledger.append(FragmentDecision(ref,'GLYPH_CONFLICT_OR_INVALID',options,outside));continue
        i,j=options[0];proposals.append((CellAddition(i,j,p),outside))
    counts=Counter(g for a,_ in proposals for g in a.piece.glyph_refs)
    additions=[]
    for a,outside in proposals:
        accepted=all(counts[g]==1 for g in a.piece.glyph_refs)
        ledger.append(FragmentDecision(a.piece.fragment,'ADDED' if accepted else 'GLYPH_CONFLICT_OR_INVALID',((a.row,a.column),),outside))
        if accepted:additions.append(a)
    box=bounding_union([baseline.body_bbox]+[a.piece.bbox for a in additions])
    return CompletionReport(baseline,tuple(additions),tuple(sorted(ledger,key=lambda d:d.fragment)),box,
        'AMBIGUOUS' if baseline.status=='AMBIGUOUS' else 'REVIEW_ONLY')

def complete_table_fragments(document:StructuredDocument,raw_pages:tuple[Page,...],configuration:dict,evidence:Evidence):
    snap=evidence.verify(document,raw_pages,configuration,_snapshot=True);out=[]
    for raw,record,sha in zip(raw_pages,snap.pages,snap.manifest['page_sha256'],strict=True):
        if raw.geometry.rotation!=0:continue
        view=_page(document,raw,record,sha)
        for a in associate(view):
            if a.disposition!='PROPOSE':continue
            baseline=_reconstruct(document,raw,record,sha,view,a)
            excluded=[r.bbox for r in view.observations if r.layer=='SEMANTIC_REGION' and r.kind in ('table','figure')
                      and r.index!=a.anchor_index and r.geometry_status=='VALID']
            out.append(complete(baseline,record,excluded))
    return tuple(out)
