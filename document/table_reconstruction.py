"""Review-only table body reconstruction using source-bound fragment pieces."""
from collections import Counter
from dataclasses import dataclass
from statistics import median
from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence
from document.native_geometry import BBox, bounding_union, contains_bbox, valid_bbox
from document.region_evidence import _page,_area
from document.region_association import associate
from document.tables import _native,_cells,TableCell

VERSION='0.1.0-experimental'
Ref=tuple[int,int,int]

@dataclass(frozen=True)
class ReconstructedCell:
    column:int
    pieces:tuple[TableCell,...]

@dataclass(frozen=True)
class ReconstructedRow:
    role:str
    cells:tuple[ReconstructedCell,...]

@dataclass(frozen=True)
class TableReconstruction:
    raw_run_id:str
    structure_run_id:str
    page:int
    raw_sha256:str
    detail_sha256:str
    record_sha256:str
    anchor_index:int
    alternative_index:int
    caption_ordinal:int
    supporting_indices:tuple[int,...]
    envelope:BBox
    body_bbox:BBox
    rows:tuple[ReconstructedRow,...]
    residual_fragments:tuple[Ref,...]
    status:str='REVIEW_ONLY'
    version:str=VERSION

def _height(b):return b[3]-b[1]
def _center(b):return (b[1]+b[3])/2

def recover_rows(core,fragments,envelope,excluded=()):
    """Preserve core rows; recover full outer rows only with unambiguous ownership."""
    n=len(core[0]);used={r for row in core for r in row}
    starts=[median(fragments[row[i]][0] for row in core) for i in range(n)]
    h=median(_height(fragments[r]) for r in used)
    # Distinct ordered column bands; no forced assignment to overlapping starts.
    if any(b-a<=h for a,b in zip(starts,starts[1:])):
        return (),tuple(sorted(r for r,b in fragments.items() if r not in used and contains_bbox(envelope,b)))
    lefts=[envelope[0]]+[x-h/2 for x in starts[1:]]
    rights=lefts[1:]+[envelope[2]]
    available={r:b for r,b in fragments.items() if r not in used and valid_bbox(b) and contains_bbox(envelope,b)
               and not any(_area(b,x)>0 for x in excluded)}
    ymin=min(fragments[r][1] for r in used);ymax=max(fragments[r][3] for r in used)
    # All first-column row anchors, including core, prevent reuse by adjacent rows.
    anchors=[(row[0],fragments[row[0]]) for row in core]
    outer=[(r,b) for r,b in available.items() if abs(b[0]-starts[0])<=h/2 and b[2]<=rights[0]
           and (_center(b)<ymin or _center(b)>ymax)]
    anchors+=outer
    proposals=[]
    for ref,box in outer:
        cells=[]
        for i in range(n):
            opts=[]
            for r,b in available.items():
                if not (lefts[i]<=b[0] and b[2]<=rights[i] and abs(_center(b)-_center(box))<=h/2):continue
                owners=[a for a,ab in anchors if abs(_center(b)-_center(ab))<=h/2]
                if owners==[ref]:opts.append(r)
            opts.sort(key=lambda r:(fragments[r][0],fragments[r][1],r))
            if not opts or not any(abs(fragments[r][0]-starts[i])<=h/2 for r in opts):
                break
            cells.append(tuple(opts))
        if len(cells)==n and cells[0]==(ref,):
            proposals.append(tuple(cells))
    counts=Counter(r for row in proposals for cell in row for r in cell)
    proposals=[row for row in proposals if all(counts[r]==1 for cell in row for r in cell)]
    recovered={r for row in proposals for cell in row for r in cell}
    return tuple(proposals),tuple(sorted(set(available)-recovered))

def _reconstruct(doc,raw,record,sha,view,a):
    regions=[o for o in view.observations if o.layer=='SEMANTIC_REGION'];by={o.index:o for o in regions}
    alt=by[a.alternative_index];anchor=by[a.anchor_index]
    core=alt.fragment_rows;refs={r for row in core for r in row}
    support=[o for o in regions if o.index in (anchor.index,alt.index) or
             (o.kind=='unknown' and o.geometry_kind=='text_grid' and o.geometry_status=='VALID' and
              refs.intersection(r for row in o.fragment_rows for r in row))]
    envelope=bounding_union([o.bbox for o in support])
    excluded=[o.bbox for o in regions if o.kind in ('table','figure') and o.index!=anchor.index and o.geometry_status=='VALID']
    fragments={tuple(f['source']):tuple(f['bbox']) for f in record['fragments']}
    outer,residual=recover_rows(core,fragments,envelope,excluded)
    lines,_=_native(record['detail'])
    rows=[]
    for role,groups in [('CORE',tuple(tuple((r,) for r in row) for row in core)),('RECOVERED',outer)]:
        for group in groups:
            cells=[]
            for col,pieces in enumerate(group):
                # Reuse native glyph mapping for each fragment, retaining separate pieces.
                mapped=[]
                for ref in pieces:
                    _,cs,_=_cells({'rows':((ref,),)},fragments,lines)
                    mapped.append(cs[0])
                cells.append(ReconstructedCell(col,tuple(mapped)))
            rows.append(ReconstructedRow(role,tuple(cells)))
    rows.sort(key=lambda row:_center(row.cells[0].pieces[0].bbox))
    all_pieces=[p for row in rows for c in row.cells for p in c.pieces]
    glyphs=[g for p in all_pieces for g in p.glyph_refs]
    status='AMBIGUOUS' if len(glyphs)!=len(set(glyphs)) or any(not p.native_text.strip() for p in all_pieces) else 'REVIEW_ONLY'
    return TableReconstruction(doc.raw_run_id,doc.structure_run_id,raw.number,record['raw_sha256'],record['detail_sha256'],sha,
        anchor.index,alt.index,a.caption_ordinal,tuple(o.index for o in support),envelope,
        bounding_union([p.bbox for p in all_pieces]),tuple(rows),residual,status)

def reconstruct_table_alternatives(document:StructuredDocument,raw_pages:tuple[Page,...],configuration:dict,evidence:Evidence):
    snap=evidence.verify(document,raw_pages,configuration,_snapshot=True);out=[]
    for raw,record,sha in zip(raw_pages,snap.pages,snap.manifest['page_sha256'],strict=True):
        if raw.geometry.rotation!=0:continue
        view=_page(document,raw,record,sha)
        for a in associate(view):
            if a.disposition=='PROPOSE':out.append(_reconstruct(document,raw,record,sha,view,a))
    return tuple(out)
