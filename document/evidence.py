"""Canonical, run-local provenance records. Hashes detect accidental changes."""
from dataclasses import asdict, dataclass
from collections import Counter, defaultdict
import hashlib
import json
from math import isfinite
from types import MappingProxyType
from typing import Mapping

from core.contracts import Page
from document.contracts import ObjectType


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def raw_digest(page: Page) -> str:
    return digest(canonical(asdict(page)))


def _freeze(value):
    """Take ownership of newly decoded JSON, exposing only readonly containers."""
    if isinstance(value, dict):
        for k,v in value.items():
            value[k] = _freeze(v)
        return MappingProxyType(value)
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value


@dataclass(frozen=True)
class _VerifiedEvidence:
    manifest: Mapping
    pages: tuple[Mapping, ...]


@dataclass(frozen=True)
class Evidence:
    manifest: str
    pages: tuple[str, ...]

    def verify(self, document, raw_pages: tuple[Page, ...], configuration: dict, *, _snapshot=False):
        manifest = json.loads(self.manifest)
        if (manifest['schema_version'] != '1.0' or manifest['raw_run_id'] != document.raw_run_id
                or manifest['structure_run_id'] != document.structure_run_id
                or manifest['configuration'] != configuration
                or manifest['projection_sha256'] != digest(canonical(asdict(document)))
                or manifest['page_sha256'] != [digest(s) for s in self.pages]
                or len(self.pages) != len(raw_pages)):
            raise ValueError('Evidence manifest mismatch')
        if any(type(p.number) is not int or p.number < 1 for p in raw_pages) or len({p.number for p in raw_pages}) != len(raw_pages):
            raise ValueError('Duplicate or invalid source page identity')
        expected = set()
        sources = {}
        records = []
        for raw, serialized in zip(raw_pages, self.pages, strict=True):
            record = verify_page(serialized, raw)
            expected.update((raw.number, 'raw', b.ordinal) for b in raw.blocks)
            expected.update((raw.number, 'region', i) for i in range(len(record['semantic']['regions'])))
            sources[raw.number] = (raw, record['semantic'])
            if _snapshot:
                records.append(record)
        nodes = manifest['nodes']
        keys = {(n['page'], n['source_kind'], n['source_index']) for n in nodes}
        ids = {n['id'] for n in nodes}
        projected = {o.object_id for o in document.objects}
        omitted = set(manifest['projection_omissions'])
        if (keys != expected or len(nodes) != len(expected) or len(ids) != len(nodes)
                or projected & omitted or projected | omitted != ids):
            raise ValueError('Evidence source partition mismatch')
        _verify_relations(manifest, document, sources)
        if _snapshot:
            return _VerifiedEvidence(_freeze(manifest), tuple(_freeze(r) for r in records))


def _index(value):
    return type(value) is int and value >= 0


def _verify_relations(manifest, document, sources):
    nodes = manifest['nodes']
    by_id = {n['id']: n for n in nodes}
    omissions = manifest['projection_omissions']
    if len(omissions) != len(set(omissions)):
        raise ValueError('Duplicate evidence projection omission')
    omitted = set(omissions)
    blocks = {p: {b.ordinal:b for b in raw.blocks} for p,(raw,_) in sources.items()}
    labels = {p: {b['ordinal']:b['kind'] for b in s['blocks']} for p,(_,s) in sources.items()}
    node_counts = Counter()
    projected_counts = Counter()
    objects = []
    expected_omitted = set()
    for n in nodes:
        p,i,k = n['page'],n['source_index'],n['source_kind']
        if type(p) is not int or not _index(i) or k not in ('raw','region') or p not in sources:
            raise ValueError('Invalid evidence node source identity')
        ident = f'p{p}:'+('b' if k=='raw' else 'r')+str(i)
        if n['id'] != ident:
            raise ValueError('Invalid evidence node identity')
        parent = n['parent']
        if parent is not None and (not isinstance(parent,str) or parent not in by_id or
                                   by_id[parent]['page'] > p or by_id[parent]['kind'] not in ('section','table','figure')):
            raise ValueError('Invalid evidence node parent')
        if not _index(n['ordinal']) or n['ordinal'] != node_counts[parent]:
            raise ValueError('Invalid evidence node ordinal')
        node_counts[parent] += 1
        raw,s = sources[p]
        if k == 'raw':
            block = blocks[p][i]
            kind,box,ids,text = labels[p][i],block.bbox,(i,),block.text
        else:
            region = s['regions'][i]
            kind,box,ids,text = region['kind'],tuple(region['bbox']),tuple(region['raw_ordinals']),None
        if kind != n['kind'] or kind not in {v.value for v in ObjectType}:
            raise ValueError('Evidence node kind mismatch')
        x0,y0,x1,y1=raw.geometry.cropbox
        if not (len(box)==4 and all(map(isfinite,box)) and
                0 <= box[0] < box[2] <= x1-x0 and 0 <= box[1] < box[3] <= y1-y0):
            expected_omitted.add(ident)
            continue
        parent = parent if parent not in omitted else None
        objects.append({'object_id':ident,'kind':kind,'parent_id':parent,
                        'ordinal':projected_counts[parent],'label':None,'text':text,
                        'locations':[{'page':p,'bbox':box,'block_ordinals':ids}]})
        projected_counts[parent] += 1
    if omitted != expected_omitted or canonical(objects) != canonical([asdict(o) for o in document.objects]):
        raise ValueError('Evidence node projection mismatch')
    # Iterative walk: no recursion depth dependence.
    done=set()
    for ident in by_id:
        seen=set()
        while ident is not None and ident not in done:
            if ident in seen:
                raise ValueError('Cyclic evidence node parent')
            seen.add(ident)
            ident=by_id[ident]['parent']
        done.update(seen)
    seen=set()
    for r in manifest['continuations']:
        p,ids,kind=r['page'],r['blocks'],r['kind']
        if (type(p) is not int or p not in blocks or kind not in ('equation','caption','paragraph') or
                len(ids)!=2 or any(not _index(i) for i in ids) or len(set(ids))!=2 or
                any(i not in blocks[p] or blocks[p][i].kind!='text' for i in ids)):
            raise ValueError('Invalid evidence continuation reference')
        key=(p,tuple(ids),kind)
        if key in seen:
            raise ValueError('Duplicate evidence continuation reference')
        seen.add(key)


def _verify_fragments(record):
    groups=defaultdict(set)
    blocks=record['detail']['blocks']
    for f in record['fragments']:
        ref=f['source']
        if len(ref)!=3 or any(not _index(i) for i in ref):
            raise ValueError('Invalid evidence fragment reference')
        bi,li,fi=ref
        if bi>=len(blocks) or li>=len(blocks[bi].get('lines',())):
            raise ValueError('Invalid evidence fragment reference')
        groups[bi,li].add(fi)
    for (bi,li), indices in groups.items():
        line=blocks[bi]['lines'][li]
        chars=sum(1 for span in line['spans'] for c in span['chars']
                  if isinstance(c['c'],str) and c['c'].strip())
        if indices!=set(range(len(indices))) or len(indices)>chars:
            raise ValueError('Invalid evidence fragment ordinal')


def verify_page(serialized: str, raw: Page) -> dict:
    record = json.loads(serialized)
    if type(record['page']) is not int or record['page'] != raw.number or record['raw_sha256'] != raw_digest(raw):
        raise ValueError('Evidence raw snapshot mismatch')
    detail = digest(canonical(record['detail']))
    if detail != record['detail_sha256'] or detail != record['semantic']['detail_sha256']:
        raise ValueError('Evidence detail snapshot mismatch')
    semantic = record['semantic']
    raw_ids = Counter(b.ordinal for b in raw.blocks)
    if (any(not _index(b.ordinal) for b in raw.blocks) or any(n != 1 for n in raw_ids.values()) or
            any(not _index(b['ordinal']) for b in semantic['blocks']) or
            Counter(b['ordinal'] for b in semantic['blocks']) != raw_ids):
        raise ValueError('Evidence block labels mismatch')
    if semantic['physical']['segmentation']['layout']['page'] != raw.number:
        raise ValueError('Evidence layout page mismatch')
    refs = {tuple(f['source']) for f in record['fragments']}
    if len(refs) != len(record['fragments']):
        raise ValueError('Duplicate evidence fragment reference')
    _verify_fragments(record)
    for region in semantic['regions']:
        if (any(not _index(i) for i in region['raw_ordinals'] + region['caption_options']) or
                not set(region['raw_ordinals'] + region['caption_options']).issubset(raw_ids)):
            raise ValueError('Broken evidence raw reference')
        grid = region['grid']
        if grid is not None and any(any(not _index(i) for i in ref) or tuple(ref) not in refs for row in grid['rows'] for ref in row):
            raise ValueError('Broken evidence detail reference')
    return record
