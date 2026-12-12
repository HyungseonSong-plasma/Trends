"""Experimental source ownership reconciliation; all original hypotheses retained."""
from dataclasses import dataclass
from document.equations import EquationSource,_extract_verified
from document.equation_context import EquationContextReport,_assess_verified
from document.table_structure import _inspect_verified
from document.table_export import _encode
from document.evidence import digest
import json

VERSION='0.1.0-experimental'

@dataclass(frozen=True)
class CellLink:
    table_sha256:str
    row:int
    column:int
    shared_nonblank:int
    fragment_refs:tuple[tuple[int,int,int],...]

@dataclass(frozen=True)
class EquationDecision:
    candidate_index:int
    disposition:str
    nonblank_glyphs:int
    links:tuple[CellLink,...]
    legacy_conflicts:tuple[int,...]

@dataclass(frozen=True)
class ReconciliationReport:
    legacy:tuple[EquationSource,...]
    prototype:EquationContextReport
    decisions:tuple[EquationDecision,...]
    table_sha256:tuple[str,...]
    version:str=VERSION

def _identity(o):
    return (o.raw_run_id,o.structure_run_id,o.page,o.raw_sha256,o.detail_sha256,o.record_sha256)

def _source_identity(s):
    return tuple(s[k] for k in ('raw_run_id','structure_run_id','page','raw_sha256','detail_sha256','record_sha256'))

def _overlap(a,b):
    return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])

def _refs(o):
    return {g.ref for p in o.parts for g in p.glyphs}

def _decision(i,o,legacy,tables):
    identity=_identity(o)
    refs={g.ref for p in o.parts for g in p.glyphs if g.text.strip()}
    links=[]
    for sha,t in tables:
        if _source_identity(t['source'])!=identity:continue
        for row in t['rows']:
            for cell in row['cells']:
                pieces=cell['pieces'];shared=set();frags=[]
                for p in pieces:
                    hit=refs&{tuple(g['ref']) for g in p['glyphs'] if g['char'].strip()}
                    if hit:
                        shared.update(hit);frags.append(tuple(p['fragment']))
                if shared:links.append(CellLink(sha,row['row'],cell['column'],len(shared),tuple(frags)))
    conflicts=tuple(j for j,l in enumerate(legacy) if _identity(l)==identity and
                    (_refs(o)&_refs(l) or _overlap(o.bbox,l.bbox)))
    if conflicts:status='LEGACY_PROTECTED'
    elif not links:status='NO_TABLE_EVIDENCE'
    elif len(links)==1 and links[0].shared_nonblank==len(refs):status='TABLE_CELL_REVIEW'
    else:status='AMBIGUOUS_TABLE_OWNERSHIP'
    return EquationDecision(i,status,len(refs),tuple(links),conflicts)

def _check(o,raw,record,sha,doc):
    if _identity(o)!=(doc.raw_run_id,doc.structure_run_id,raw.number,record['raw_sha256'],record['detail_sha256'],sha):
        raise ValueError('Equation source identity mismatch')
    for p in o.parts:
        for g in p.glyphs:
            if len(g.ref)!=4 or any(type(i) is not int or i<0 for i in g.ref):raise ValueError('Invalid glyph ref')
            bi,li,si,ci=g.ref
            ch=record['detail']['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]
            if (g.text,g.bbox,g.origin)!=(ch['c'],tuple(ch['bbox']),tuple(ch['origin'])):raise ValueError('Glyph source mismatch')

def reconcile_table_equations(document,raw_pages,configuration,evidence):
    """One verified snapshot; redirect to review only, never discard source objects."""
    return _reconcile_verified(document,raw_pages,evidence.verify(document,raw_pages,configuration,_snapshot=True))

def _reconcile_verified(document,raw_pages,snap):
    return _reconcile_with_tables(document,raw_pages,snap)[0]

def _reconcile_with_tables(document,raw_pages,snap):
    records={p.number:(p,r,s) for p,r,s in zip(raw_pages,snap.pages,snap.manifest['page_sha256'],strict=True)}
    legacy=_extract_verified(document,raw_pages,snap)
    prototype=_assess_verified(document,raw_pages,snap)
    for o in (*legacy,*prototype.candidates):
        _check(o,*records[o.page],document)
    tables=[]
    for t in _inspect_verified(document,raw_pages,snap):
        raw,record,_=records[t.completion.baseline.page]
        serialized=_encode(t,raw,record)
        tables.append((digest(serialized),json.loads(serialized)))
    decisions=tuple(_decision(i,o,legacy,tables) for i,o in enumerate(prototype.candidates))
    return ReconciliationReport(legacy,prototype,decisions,tuple(sha for sha,_ in tables)),tuple(tables)
