"""Synthetic extractor fixtures only: keep edited hypothesis and projection consistent.

This is not product validation or a method of repairing actual evidence.
"""
from collections import Counter
from dataclasses import asdict, replace
from math import isfinite
from document.contracts import DocumentObject, SourceLocation, ObjectType
from document.evidence import Evidence, canonical, digest

def consistent_fixture(doc,pages,conf,manifest,record):
    raw=pages[0]
    blocks={b.ordinal:b for b in raw.blocks}
    labels={b['ordinal']:b['kind'] for b in record['semantic']['blocks']}
    counts=Counter(); locations={}; texts={}
    kinds={n['id']: (labels[n['source_index']] if n['source_kind']=='raw' else record['semantic']['regions'][n['source_index']]['kind']) for n in manifest['nodes']}
    for n in manifest['nodes']:
        if n['parent'] is not None and kinds[n['parent']] not in ('section','table','figure'):
            n['parent']=None
    for n in manifest['nodes']:
        i=n['source_index']
        if n['source_kind']=='raw':
            b=blocks[i]; n['kind']=labels[i]; box=b.bbox; ids=(i,); text=b.text
        else:
            r=record['semantic']['regions'][i]; n['kind']=r['kind']; box=tuple(r['bbox']); ids=tuple(r['raw_ordinals']); text=None
        n['ordinal']=counts[n['parent']];counts[n['parent']]+=1
        x0,y0,x1,y1=raw.geometry.cropbox
        if len(box)==4 and all(map(isfinite,box)) and 0<=box[0]<box[2]<=x1-x0 and 0<=box[1]<box[3]<=y1-y0:
            locations[n['id']]=SourceLocation(raw.number,box,ids);texts[n['id']]=text
    counts.clear(); objects=[]
    for n in manifest['nodes']:
        if n['id'] not in locations: continue
        parent=n['parent'] if n['parent'] in locations else None
        objects.append(DocumentObject(n['id'],ObjectType(n['kind']),parent,counts[parent],None,texts[n['id']],(locations[n['id']],)))
        counts[parent]+=1
    doc=replace(doc,objects=tuple(objects))
    manifest['projection_omissions']=[n['id'] for n in manifest['nodes'] if n['id'] not in locations]
    manifest['projection_sha256']=digest(canonical(asdict(doc)))
    page=canonical(record);manifest['page_sha256']=[digest(page)]
    return doc,pages,conf,Evidence(canonical(manifest),(page,))
