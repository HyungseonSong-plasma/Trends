"""Canonical source-first JSON for review-only table hypotheses."""
import json
from math import isfinite
from document.evidence import canonical
from document.native_geometry import valid_bbox,center_inside,bounding_union
from document.table_structure import _inspect_verified

VERSION='0.1.0-experimental'

def _need(ok,message):
    if not ok:raise ValueError(message)

def _glyph(detail,ref):
    _need(len(ref)==4 and all(type(i) is int and i>=0 for i in ref),'Invalid glyph reference')
    bi,li,si,ci=ref
    span=detail['blocks'][bi]['lines'][li]['spans'][si]
    g=span['chars'][ci]
    _need(valid_bbox(g['bbox']) and len(g['origin'])==2 and all(map(isfinite,g['origin'])) and isinstance(g['c'],str),'Invalid glyph')
    _need(isinstance(span['font'],str) and isfinite(span['size']) and span['size']>0 and type(span['flags']) is int,'Invalid span')
    return {'ref':ref,'char':g['c'],'bbox':tuple(g['bbox']),'origin':tuple(g['origin']),
            'font':span['font'],'size':span['size'],'flags':span['flags']}

def _piece(ref,fragments,detail):
    _need(len(ref)==3 and all(type(i) is int and i>=0 for i in ref) and ref in fragments,'Invalid fragment')
    box=fragments[ref];_need(valid_bbox(box),'Invalid fragment box')
    bi,li,_=ref;line=detail['blocks'][bi]['lines'][li];glyphs=[]
    for si,s in enumerate(line['spans']):
        for ci,g in enumerate(s['chars']):
            _need(valid_bbox(g['bbox']) and isinstance(g['c'],str),'Invalid native line glyph')
            if center_inside(box,g['bbox']):glyphs.append(_glyph(detail,(bi,li,si,ci)))
    text=''.join(g['char'] for g in glyphs)
    _need(bool(text.strip()),'Empty piece')
    return {'fragment':ref,'bbox':box,'native_text':text,'glyphs':glyphs}

def _partition(ranges,n):
    return not ranges or (ranges[0][0]==0 and ranges[-1][1]==n and
        all(type(a) is int and type(b) is int and 0<=a<b<=n for a,b in ranges) and
        all(a[1]==b[0] for a,b in zip(ranges,ranges[1:])))

def _build(source,rows,headers,groups,ledger,record):
    fragments={tuple(f['source']):tuple(f['bbox']) for f in record['fragments']}
    _need(len(fragments)==len(record['fragments']),'Duplicate fragments')
    detail=record['detail'];owners={};glyphs=set();boxes=[]
    def take(ref,owner):
        ref=tuple(ref);_need(ref not in owners,'Duplicate fragment ownership')
        p=_piece(ref,fragments,detail)
        refs={tuple(g['ref']) for g in p['glyphs']}
        _need(len(refs)==len(p['glyphs']) and not refs&glyphs,'Duplicate glyph ownership')
        owners[ref]=owner;glyphs.update(refs);boxes.append(p['bbox']);return p
    _need(bool(rows) and bool(rows[0][1]),'Empty table')
    n=len(rows[0][1]);body=[]
    for i,(role,cells) in enumerate(rows):
        _need(role in ('CORE','RECOVERED') and len(cells)==n and all(cells),'Invalid row')
        body.append({'row':i,'role':role,'cells':[{'column':j,'pieces':[take(ref,('BODY',i,j)) for ref in cell]} for j,cell in enumerate(cells)]})
    _need(_partition([x[1] for x in headers],n) and _partition([x[1] for x in groups],len(body)),'Invalid span partition')
    hs=[];gs=[]
    for i,(ref,span,unit_refs) in enumerate(headers):
        p=take(ref,('HEADER',i));by={tuple(g['ref']):g['char'] for g in p['glyphs']}
        ur=[tuple(r) for r in unit_refs]
        _need(len(ur)==len(set(ur)) and set(ur)<=by.keys(),'Invalid unit glyph references')
        hs.append({'columns':span,'status':'INFERRED_SPAN','piece':p,
                   'unit_literal':''.join(by[r] for r in ur) if ur else None,'unit_glyph_refs':ur})
    for i,(ref,span) in enumerate(groups):
        gs.append({'rows':span,'status':'INFERRED_RANGE','piece':take(ref,('GROUP',i))})
    entries=[];seen=set()
    for ref,disposition,options,outside in ledger:
        ref=tuple(ref);_need(ref in fragments and ref not in seen,'Invalid ledger identity');seen.add(ref)
        owner=owners.get(ref)
        if owner and owner[0]=='BODY':
            _need(disposition in ('BASELINE','ADDED') and tuple(map(tuple,options))==(owner[1:],),'Body ledger mismatch')
        elif owner:
            _need(disposition=='UNRESOLVED_IN_ENVELOPE' and not options and not outside,'Metadata ledger mismatch')
        else:
            _need(disposition not in ('BASELINE','ADDED'),'Missing body owner')
        entries.append({'fragment':ref,'bbox':fragments[ref],'original_disposition':disposition,
                        'options':options,'outside_envelope':outside,'owner':owner})
    _need(seen==fragments.keys(),'Ledger incomplete')
    return {'schema_version':VERSION,'status':'REVIEW_ONLY','scientific_fidelity':'NOT_EVALUATED',
        'coordinate_system':'unrotated PDF points, top-left origin','index_convention':'zero-based, half-open ranges',
        'piece_order':'baseline then additions; not semantic reading order',
        'source':source,'shape':(len(body),n),'bbox':bounding_union(boxes),
        'rows':body,'headers':hs,'groups':gs,'fragment_ledger':entries}

def _encode(report,raw,record):
    c=report.completion;t=c.baseline
    _need(report.status=='REVIEW_ONLY' and c.status=='REVIEW_ONLY' and t.status=='REVIEW_ONLY','Ambiguous table')
    source={'raw_run_id':t.raw_run_id,'structure_run_id':t.structure_run_id,'page':t.page,
            'raw_sha256':t.raw_sha256,'detail_sha256':t.detail_sha256,'record_sha256':t.record_sha256,
            'anchor_index':t.anchor_index,'alternative_index':t.alternative_index,'caption_ordinal':t.caption_ordinal,
            'cropbox':raw.geometry.cropbox,'rotation':raw.geometry.rotation}
    rows=[];expected={}
    def remember(p):
        _need(p.fragment not in expected,'Duplicate source piece');expected[p.fragment]=p;return p.fragment
    for i,row in enumerate(t.rows):
        cells=[]
        for j,cell in enumerate(row.cells):
            _need(cell.column==j,'Invalid column index')
            cells.append([remember(p) for p in cell.pieces]+[remember(a.piece) for a in c.additions if (a.row,a.column)==(i,j)])
        rows.append((row.role,cells))
    headers=[(remember(h.piece),h.columns,h.unit_glyph_refs) for h in report.headers]
    groups=[(remember(g.piece),g.rows) for g in report.groups]
    ledger=[(d.fragment,d.disposition,d.options,d.outside_envelope) for d in c.ledger]
    payload=_build(source,rows,headers,groups,ledger,record)
    actual=[p for r in payload['rows'] for cell in r['cells'] for p in cell['pieces']]+[x['piece'] for x in payload['headers']+payload['groups']]
    _need(len(actual)==len(expected),'Source piece count drift')
    for p in actual:
        e=expected[p['fragment']]
        _need(p['bbox']==e.bbox and p['native_text']==e.native_text and tuple(g['ref'] for g in p['glyphs'])==e.glyph_refs,'Piece source drift')
    _need([h['unit_literal'] for h in payload['headers']]==[h.unit_literal for h in report.headers],'Unit literal drift')
    _need(payload['bbox']==report.structure_bbox,'Structure bbox drift')
    return canonical(payload)

def export_tables(document,raw_pages,configuration,evidence):
    """Return canonical JSON strings; caller explicitly chooses where to store them."""
    snap=evidence.verify(document,raw_pages,configuration,_snapshot=True)
    records={p.number:(p,r) for p,r in zip(raw_pages,snap.pages,strict=True)}
    return tuple(_encode(x,*records[x.completion.baseline.page]) for x in _inspect_verified(document,raw_pages,snap))

def verify_table_export(serialized,document,raw_pages,configuration,evidence):
    """Exact canonical source replay, not scientific validation or authentication."""
    _need(isinstance(serialized,str) and serialized in export_tables(document,raw_pages,configuration,evidence),'Export source replay mismatch')
    return json.loads(serialized)
