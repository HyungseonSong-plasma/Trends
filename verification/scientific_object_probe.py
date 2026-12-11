"""Frozen development/regression corpus comparison; no semantic accuracy claim."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path

from document.evidence import canonical, digest
from document.integrated_parser import IntegratedParser
from document.scientific_objects import extract_scientific_objects
from reader.pdf_reader import PDFReader, horizontal_fragments

ROOT = Path(__file__).resolve().parent
TYPES = ('equation', 'table', 'figure')


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def independent_overlap_check(result):
    """Pairwise intersection oracle, not the product's inverted index."""
    from itertools import combinations
    objects = []
    for i, item in enumerate(result.equations):
        raw = {p.raw_ordinal for p in item.parts}
        glyphs = {g.ref for p in item.parts for g in p.glyphs}
        objects.append((('equation',i),item.page,raw,glyphs))
    for i, item in enumerate(result.tables):
        objects.append((('table',i),item.page,set(item.raw_ordinals)|set(item.caption_options),
                        {g for cell in item.cells for g in cell.glyph_refs}))
    for i, item in enumerate(result.figures):
        objects.append((('figure',i),item.page,set(item.image_ordinals)|{c.raw_ordinal for c in item.captions},
                        {g for part in (*item.captions,*item.figure_text) for g in part.glyph_refs}))
    expected = {}
    for (a,ap,ar,ag),(b,bp,br,bg) in combinations(objects,2):
        if ap != bp or a[0] == b[0]:
            continue
        for key in [(ap,'raw_block',(r,)) for r in ar & br] + [(ap,'native_glyph',r) for r in ag & bg]:
            expected.setdefault(key,set()).update((a,b))
    actual = {(o.page,o.reference_kind,o.reference):{(owner.kind,owner.index) for owner in o.owners}
              for o in result.overlaps}
    if len(actual) != len(result.overlaps) or expected != actual:
        raise ValueError('Independent cross-kind overlap comparison mismatch')


def run(pdf_root, manifest, baselines, selected=None):
    expected = {kind: {r['id']: r for r in rows}
                for kind, rows in baselines.items()}
    results = []
    eligible = {r[0] for r in manifest['papers'] if r[2] in ('regression','development')}
    if selected is not None and (not selected or not set(selected) <= eligible):
        raise ValueError('Selection must be nonempty and exclude holdouts')
    for ident, name, role, count, size, sha in manifest['papers']:
        if ident not in eligible or (selected is not None and ident not in selected):
            continue
        path = pdf_root / name
        if path.stat().st_size != size or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError('PDF identity mismatch: ' + ident)
        reader, parser = PDFReader(), IntegratedParser()
        inputs = tuple((p,d,horizontal_fragments(d)) for p,d in reader.pages_with_detail(path))
        raw = tuple(p for p,_,_ in inputs)
        if len(raw) != count:
            raise ValueError('Page count mismatch: ' + ident)
        doc, _, evidence = parser.parse('structure-'+ident,'raw-'+ident,raw,inputs)
        before = digest(canonical([asdict(doc),asdict(evidence)]))
        if any(expected[k][ident]['source_sha256'] != before for k in TYPES):
            raise ValueError('Frozen source mismatch: ' + ident)
        conf = parser.configuration()
        result = extract_scientific_objects(doc,raw,conf,evidence)
        if before != digest(canonical([asdict(doc),asdict(evidence)])):
            raise ValueError('Source mutation: ' + ident)
        row = {'id':ident, 'pages':count, 'source_sha256':before,
               'evidence_manifest_sha256':result.evidence_manifest_sha256}
        for kind in TYPES:
            objects = getattr(result,kind+'s')
            key = kind+'_sha256'
            current = digest(canonical([asdict(o) for o in objects]))
            if current != expected[kind][ident][key]:
                raise ValueError('Frozen object mismatch: '+ident+' '+kind)
            if len(objects) != expected[kind][ident][kind+'_hypotheses']:
                raise ValueError('Frozen count mismatch: '+ident+' '+kind)
            row[key] = current
            row[kind+'_hypotheses'] = len(objects)
            row[kind+'_status'] = dict(Counter(o.status for o in objects))
        independent_overlap_check(result)
        row['overlap_oracle'] = 'PASS'
        # Store only local references and owner indices, never article text.
        row['overlaps'] = [asdict(o) for o in result.overlaps]
        row['overlap_counts'] = dict(Counter(o.reference_kind for o in result.overlaps))
        row['result_sha256'] = digest(canonical(asdict(result)))
        row['frozen_comparison'] = 'PASS'
        results.append(row)
    if not results or {r['id'] for r in results} != (eligible if selected is None else set(selected)):
        raise ValueError('Incomplete corpus comparison')
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pdf_root', type=Path)
    p.add_argument('--manifest', type=Path, default=ROOT/'rev04c'/'corpus_subset.json')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--select', nargs='+')
    a = p.parse_args()
    baseline = {kind:load(ROOT/('rev04'+letter)/'final_result.json')
                for kind,letter in zip(TYPES,'abc',strict=True)}
    rows = run(a.pdf_root,load(a.manifest),baseline,a.select)
    a.output.write_text(json.dumps(rows,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
