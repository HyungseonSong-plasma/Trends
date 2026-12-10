"""Independent structural checks and visual precedence proxy, no holdout tuning."""
import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from document.hierarchy import reconstruct_document
from document.semantic import classify_page
from reader.pdf_reader import PDFReader, horizontal_fragments
from verification.reader_candidate import CandidateReader
from verification.fine_geometry_candidate import candidate_fragments
from verification.semantic_probe import canonical, check


def check_tree(pairs, result):
    expected = {(p.number,'raw',b.ordinal) for p,s in pairs for b in p.blocks}
    expected |= {(p.number,'region',i) for p,s in pairs for i in range(len(s.regions))}
    nodes = {n.id:n for n in result.nodes}
    assert len(nodes) == len(result.nodes) == len(expected)
    assert {(n.page,n.source_kind,n.source_index) for n in result.nodes} == expected
    assert result.pages == tuple(s for p,s in pairs)
    siblings = defaultdict(list)
    children = defaultdict(list)
    for n in result.nodes:
        siblings[n.parent].append(n.ordinal)
        children[n.parent].append(n)
        seen = {n.id}
        current = n
        while current.parent is not None:
            assert current.parent not in seen and current.parent in nodes
            seen.add(current.parent)
            current = nodes[current.parent]
    assert all(sorted(v)==list(range(len(v))) for v in siblings.values())
    for p,s in pairs:
        labels = {b.ordinal:b.kind for b in s.blocks}
        uncertain = {b.ordinal for b in s.blocks if b.reason == 'unresolved_geometry'}
        for b in p.blocks:
            n = nodes[f'p{p.number}:b{b.ordinal}']
            assert n.kind == labels[b.ordinal]
            if b.ordinal in uncertain:
                assert n.parent is None
        for j,r in enumerate(s.regions):
            n = nodes[f'p{p.number}:r{j}']
            assert n.kind == r.kind
            if children[n.id]:
                assert r.kind.value in ('table','figure') and len(r.caption_options)==1
                assert {(x.page,x.source_kind,x.source_index) for x in children[n.id]} == {(p.number,'raw',i) for i in (*r.raw_ordinals,*r.caption_options)}
    for c in result.continuations:
        assert len(set(c.blocks))==2 and all((c.page,'raw',i) in expected for i in c.blocks)


def score_pair(page, semantic, left, right, relation):
    if relation == 'ambiguous':
        return 'REFERENCE_AMBIGUOUS'
    def members(box):
        result = set()
        for b in page.blocks:
            if b.kind != 'text':
                continue
            x0,y0,x1,y1=b.bbox
            x,y=(x0+x1)/2,(y0+y1)/2
            if box[0]<=x<=box[2] and box[1]<=y<=box[3]:
                result.add(b.ordinal)
        return result
    a,b=members(left),members(right)
    if not a or not b or a&b:
        return 'UNMAPPED'
    ranks={i:j for j,i in enumerate(semantic.physical.segmentation.layout.reading_order)}
    if not (a|b).issubset(ranks):
        return 'UNRESOLVED'
    return 'MATCH' if max(ranks[i] for i in a)<min(ranks[i] for i in b) else 'MISMATCH'


def run(root, base):
    manifest=json.loads((base/'rev03_03c/corpus_manifest.json').read_text())
    before={(r['reader'],r['id']):r for r in json.loads((base/'rev03_04a/result_final.json').read_text())}
    refs=json.loads((base/'rev03_04b/precedence.json').read_text())['pairs']
    equations=json.loads((base/'rev03_04a/reference.json').read_text())['block_boxes']
    reports=[]
    for reader,adapt in ((PDFReader(),horizontal_fragments),(CandidateReader(trusted_fixtures=True),candidate_fragments)):
        for ident,name,_,role,pages,size,digest in manifest['papers']:
            if role=='holdout': continue
            path=root/name
            assert path.stat().st_size==size and hashlib.sha256(path.read_bytes()).hexdigest()==digest
            raw_hash,sem_hash=hashlib.sha256(),hashlib.sha256()
            pairs=[]
            precedence=[]
            for p in reader.pages(path):
                detail=reader.detailed_layout(path,p.number)
                fs=adapt(detail)
                s=classify_page(p,fs,detail_sha256=hashlib.sha256(canonical(detail)).hexdigest())
                check(p,fs,s)
                raw_hash.update(canonical([asdict(p),asdict(s.physical)])+b'\n')
                sem_hash.update(canonical(asdict(s))+b'\n')
                pairs.append((p,s))
                for id_,num,a,b,rel in refs:
                    if id_==ident and num==p.number:
                        precedence.append({'page':num,'reference':rel,'result':score_pair(p,s,a,b,rel)})
            assert len(pairs)==pages
            old=before[reader.info.engine,ident]
            assert raw_hash.hexdigest()==old['raw_layout_sha256'] and sem_hash.hexdigest()==old['semantic_sha256']
            times=[]
            for _ in range(3):
                start=perf_counter(); result=reconstruct_document(pairs); times.append(perf_counter()-start)
            check_tree(pairs,result)
            assert result==reconstruct_document(pairs)
            equation_scores=[]
            for ident_, num, kind, box in equations:
                if ident_ != ident or kind != 'equation': continue
                p,s = pairs[num-1]
                by_id={b.ordinal:b for b in p.blocks}
                from verification.semantic_probe import iou
                prior=max((iou(box,by_id[b.ordinal].bbox) for b in s.blocks if b.kind.value=='equation'),default=0.)
                candidates=[]
                for c in result.continuations:
                    if c.page != num or c.kind.value != 'equation': continue
                    a,b=(by_id[i].bbox for i in c.blocks)
                    union=(min(a[0],b[0]),min(a[1],b[1]),max(a[2],b[2]),max(a[3],b[3]))
                    candidates.append(iou(box,union))
                equation_scores.append({'page':num,'before_iou':round(prior,6),'after_iou':round(max([prior,*candidates]),6)})
            counts=Counter(n.reason for n in result.nodes)
            row=dict(reader=reader.info.engine,id=ident,pages=pages,raw_blocks=sum(len(p.blocks) for p,s in pairs),
                     nodes=len(result.nodes),region_nodes=sum(n.source_kind=='region' for n in result.nodes),
                     reasons=dict(counts),continuations=dict(Counter(c.kind.value for c in result.continuations)),
                     precedence=precedence,equation_scores=equation_scores,raw_layout_sha256=raw_hash.hexdigest(),semantic_sha256=sem_hash.hexdigest(),
                     hierarchy_sha256=hashlib.sha256(canonical(asdict(result))).hexdigest(),median_ms_per_page=round(1000*median(times)/pages,5))
            reports.append(row); print(reader.info.engine,ident,pages,len(result.nodes),dict(counts),row['continuations'],flush=True)
    return reports


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    rows=run(a.root,Path(__file__).parent)
    with a.output.open('x') as f:json.dump(rows,f,indent=2);f.write('\n')
