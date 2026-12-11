"""Review-only alternatives to existing table grid/caption associations."""
from collections import Counter
from dataclasses import dataclass
from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence
from document.region_evidence import PageRegionEvidence,_page,_area

VERSION='0.1.0-experimental'

@dataclass(frozen=True)
class GridAlternative:
    anchor_index: int
    alternative_index: int
    caption_ordinal: int
    anchor_shape: tuple[int,int]
    alternative_shape: tuple[int,int]
    shared_fragments: int
    anchor_fragments: int
    alternative_fragments: int
    disposition: str

@dataclass(frozen=True)
class RegionAssociationReport:
    evidence: PageRegionEvidence
    alternatives: tuple[GridAlternative,...]
    version: str=VERSION

def _grid(o):
    rows=o.fragment_rows
    if o.geometry_kind!='text_grid' or o.geometry_status!='VALID' or not rows or not rows[0]:
        return None
    if any(len(r)!=len(rows[0]) for r in rows):return None
    refs=[f for r in rows for f in r]
    if len(refs)!=len(set(refs)):return None
    return (len(rows),len(rows[0])),frozenset(refs)

def associate(view):
    """Do not modify any observation, or use a draft/reference in decisions."""
    regions=[r for r in view.observations if r.layer=='SEMANTIC_REGION']
    typed=[r for r in regions if r.kind in ('table','figure')]
    grids={r.index:g for r in regions if (g:=_grid(r)) is not None}
    pairs=[]
    for a in typed:
        if a.kind!='table' or len(a.caption_options)!=1 or a.index not in grids:continue
        ash,ar=grids[a.index]
        for b in regions:
            if b.kind!='unknown' or b.caption_options or b.index not in grids:continue
            bsh,br=grids[b.index];shared=len(ar&br)
            if not (bsh[1]>ash[1] and 3*bsh[0]>=2*ash[0] and len(br)>=2*len(ar)
                    and 2*shared>=len(ar) and _area(a.bbox,b.bbox)>0):continue
            if any(t.index!=a.index and
                   ((t.index in grids and bool(br&grids[t.index][1])) or
                    (t.geometry_status=='VALID' and _area(t.bbox,b.bbox)>0))
                   for t in typed):continue
            pairs.append((a,b,ash,bsh,shared,len(ar),len(br)))
    ac=Counter(a.index for a,b,*_ in pairs);bc=Counter(b.index for a,b,*_ in pairs)
    return tuple(GridAlternative(a.index,b.index,a.caption_options[0],ash,bsh,shared,na,nb,
                 'PROPOSE' if ac[a.index]==bc[b.index]==1 else 'AMBIGUOUS')
                 for a,b,ash,bsh,shared,na,nb in pairs)

def inspect_region_associations(document: StructuredDocument,raw_pages: tuple[Page,...],
                                configuration: dict,evidence: Evidence) -> tuple[RegionAssociationReport,...]:
    snapshot=evidence.verify(document,raw_pages,configuration,_snapshot=True)
    views=(_page(document,p,r,s) for p,r,s in zip(raw_pages,snapshot.pages,snapshot.manifest['page_sha256'],strict=True))
    return tuple(RegionAssociationReport(v,associate(v)) for v in views)
