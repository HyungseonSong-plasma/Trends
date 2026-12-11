"""Experimental read-only region evidence. Layers are not a document partition."""
from dataclasses import dataclass
from math import isfinite
from core.contracts import Page
from document.contracts import StructuredDocument
from document.evidence import Evidence
from document.native_geometry import BBox,valid_bbox

VERSION='0.1.0-experimental'

@dataclass(frozen=True)
class RegionObservation:
    layer: str
    index: int
    kind: str
    geometry_kind: str
    bbox: BBox | None
    geometry_status: str
    reason: str
    raw_ordinals: tuple[int,...]
    fragment_rows: tuple[tuple[tuple[int,int,int],...],...]
    caption_options: tuple[int,...]
    parent_region_ordinal: int | None = None

@dataclass(frozen=True)
class RegionOverlap:
    left_index: int
    right_index: int
    area: float

@dataclass(frozen=True)
class PageRegionEvidence:
    raw_run_id: str
    structure_run_id: str
    page: int
    raw_sha256: str
    detail_sha256: str
    record_sha256: str
    rotation: int
    observations: tuple[RegionObservation,...]
    overlaps: tuple[RegionOverlap,...]
    version: str=VERSION

def _geometry(box):
    b=tuple(box)
    if not all(isfinite(x) for x in b):
        return None,'UNRESOLVED'
    return b,'VALID' if valid_bbox(b) else 'UNRESOLVED'

def _area(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))

def _page(document,raw,record,sha):
    semantic=record['semantic']
    labels={r['ordinal']:r for r in semantic['blocks']}
    items=[]
    def add(layer,index,kind,geometry_kind,box,reason,raw_ids,rows=(),captions=(),parent=None):
        b,status=_geometry(box)
        items.append(RegionObservation(layer,index,kind,geometry_kind,b,status,reason,tuple(raw_ids),
            tuple(tuple(tuple(ref) for ref in row) for row in rows),tuple(captions),parent))
    for b in raw.blocks:
        l=labels[b.ordinal]
        add('RAW_BLOCK',b.ordinal,l['kind'],b.kind,b.bbox,l['reason'],(b.ordinal,))
    for p in semantic['physical']['candidates']:
        add('PHYSICAL_CANDIDATE',p['ordinal'],'unknown',p['kind'],p['bbox'],'physical_geometry_only',
            p['block_ordinals'],parent=p['region_ordinal'])
    for i,r in enumerate(semantic['regions']):
        grid=r['grid']
        add('SEMANTIC_REGION',i,r['kind'],'text_grid' if grid is not None else 'raw_region',
            r['bbox'],r['reason'],r['raw_ordinals'],grid['rows'] if grid is not None else (),r['caption_options'])
    regions=[r for r in items if r.layer=='SEMANTIC_REGION' and r.geometry_status=='VALID']
    overlaps=tuple(RegionOverlap(a.index,b.index,area) for i,a in enumerate(regions)
        for b in regions[i+1:] if (area:=_area(a.bbox,b.bbox))>0)
    return PageRegionEvidence(document.raw_run_id,document.structure_run_id,raw.number,
        record['raw_sha256'],record['detail_sha256'],sha,raw.geometry.rotation,tuple(items),overlaps)

def inspect_region_evidence(document: StructuredDocument,raw_pages: tuple[Page,...],
                            configuration: dict,evidence: Evidence) -> tuple[PageRegionEvidence,...]:
    """All evidence is verified once; no semantic promotion, ownership or mutation."""
    snapshot=evidence.verify(document,raw_pages,configuration,_snapshot=True)
    return tuple(_page(document,p,r,s) for p,r,s in zip(raw_pages,snapshot.pages,snapshot.manifest['page_sha256'],strict=True))
