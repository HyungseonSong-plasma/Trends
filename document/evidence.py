"""Canonical, run-local provenance records. Hashes detect accidental changes."""
from dataclasses import asdict, dataclass
from collections import Counter
import hashlib
import json

from core.contracts import Page


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def raw_digest(page: Page) -> str:
    return digest(canonical(asdict(page)))


@dataclass(frozen=True)
class Evidence:
    manifest: str
    pages: tuple[str, ...]

    def verify(self, document, raw_pages: tuple[Page, ...], configuration: dict):
        manifest = json.loads(self.manifest)
        if (manifest['schema_version'] != '1.0' or manifest['raw_run_id'] != document.raw_run_id
                or manifest['structure_run_id'] != document.structure_run_id
                or manifest['configuration'] != configuration
                or manifest['projection_sha256'] != digest(canonical(asdict(document)))
                or manifest['page_sha256'] != [digest(s) for s in self.pages]
                or len(self.pages) != len(raw_pages)):
            raise ValueError('Evidence manifest mismatch')
        expected = set()
        for raw, serialized in zip(raw_pages, self.pages, strict=True):
            record = verify_page(serialized, raw)
            expected.update((raw.number, 'raw', b.ordinal) for b in raw.blocks)
            expected.update((raw.number, 'region', i) for i in range(len(record['semantic']['regions'])))
        nodes = manifest['nodes']
        keys = {(n['page'], n['source_kind'], n['source_index']) for n in nodes}
        ids = {n['id'] for n in nodes}
        projected = {o.object_id for o in document.objects}
        omitted = set(manifest['projection_omissions'])
        if (keys != expected or len(nodes) != len(expected) or len(ids) != len(nodes)
                or projected & omitted or projected | omitted != ids):
            raise ValueError('Evidence source partition mismatch')


def verify_page(serialized: str, raw: Page) -> dict:
    record = json.loads(serialized)
    if record['page'] != raw.number or record['raw_sha256'] != raw_digest(raw):
        raise ValueError('Evidence raw snapshot mismatch')
    detail = digest(canonical(record['detail']))
    if detail != record['detail_sha256'] or detail != record['semantic']['detail_sha256']:
        raise ValueError('Evidence detail snapshot mismatch')
    semantic = record['semantic']
    raw_ids = Counter(b.ordinal for b in raw.blocks)
    if Counter(b['ordinal'] for b in semantic['blocks']) != raw_ids:
        raise ValueError('Evidence block labels mismatch')
    if semantic['physical']['segmentation']['layout']['page'] != raw.number:
        raise ValueError('Evidence layout page mismatch')
    refs = {tuple(f['source']) for f in record['fragments']}
    if len(refs) != len(record['fragments']):
        raise ValueError('Duplicate evidence fragment reference')
    for region in semantic['regions']:
        if not set(region['raw_ordinals'] + region['caption_options']).issubset(raw_ids):
            raise ValueError('Broken evidence raw reference')
        grid = region['grid']
        if grid is not None and any(tuple(ref) not in refs for row in grid['rows'] for ref in row):
            raise ValueError('Broken evidence detail reference')
    return record
