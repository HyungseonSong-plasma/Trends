"""Two-process legacy v3 -> integrated v4 regression, local PDFs/DB only."""
import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import resource
from time import perf_counter

from core.ingestion_service import IngestionService
from document.structure_parser import StructureParser
from reader.pdf_reader import PDFReader, horizontal_fragments
from storage.document_repository import SQLiteRepository
from storage.source_storage import LocalSourceStore
from storage.structure_repository import StructureRepository


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


OLD_TABLES = ('sources','runs','pages','blocks','structure_runs','document_objects','source_locations')


def table_hashes(db):
    with db.connect() as c:
        return {table:sha(c.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall()) for table in OLD_TABLES}


def render_hashes(reader,path,count):
    results=[]
    # All pages at 72 dpi and one representative page at two higher resolutions.
    for dpi, pages in [(72,range(1,count+1)),(144,[1]),(300,[1])]:
        for n in pages:
            results.append(hashlib.sha256(reader.render(path,n,dpi=dpi)).hexdigest())
    return results


def run(mode,root,work,manifest,previous):
    db=SQLiteRepository(work/'research.sqlite3'); store=LocalSourceStore(work/'sources')
    reader=PDFReader(); repo=StructureRepository(db)
    if mode=='integrated':
        from document.integrated_parser import IntegratedParser
        if table_hashes(db)!=previous['legacy_tables']:
            raise ValueError('Legacy data altered by migration')
        old={r['id']:r for r in previous['papers']}
    rows=[]
    for ident,name,_,role,count,size,expected in manifest['papers']:
        if role=='holdout':continue
        path=root/name
        if path.stat().st_size!=size or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('PDF identity mismatch')
        if mode=='baseline':
            raw=IngestionService(store,db,reader).ingest(path)['run_id']
            pages=db.read_pages(raw)
            parser=StructureParser(); run_id=repo.start(raw,parser.name,parser.version,parser.configuration())
            doc,issues=parser.parse(run_id,raw,pages); result=repo.complete(doc,issues)
            details=[]; raw_hashes=[]; elapsed=0.; it=iter(reader.pages(path))
            while True:
                t=perf_counter()
                try:p=next(it)
                except StopIteration:break
                detail=reader.detailed_layout(path,p.number)
                elapsed+=perf_counter()-t
                raw_hashes.append(sha(asdict(p)))
                details.append(sha(detail))
            row={'id':ident,'raw':raw,'legacy_run':run_id,'legacy_status':'FAILED' if any(i.severity=='ERROR' for i in result) else 'SUCCEEDED',
                 'legacy_doc_sha':sha(asdict(doc)), 'legacy_issues_sha':sha([asdict(i) for i in result]),
                 'raw_hashes':raw_hashes,'detail_hashes':details,'extraction_ms_per_page':1000*elapsed/count,
                 'render_hashes':render_hashes(reader,path,count)}
        else:
            prior=old[ident]; raw=prior['raw']; pages=db.read_pages(raw)
            legacy=StructureParser(); doc,issues=legacy.parse(prior['legacy_run'],raw,pages)
            from document.validation import validate_structure
            assert sha(asdict(doc))==prior['legacy_doc_sha']
            assert sha([asdict(i) for i in validate_structure(doc,pages)+issues])==prior['legacy_issues_sha']
            if prior['legacy_status']=='SUCCEEDED': assert repo.load(prior['legacy_run'])==doc
            assert [sha(asdict(p)) for p in pages]==prior['raw_hashes']
            assert render_hashes(reader,path,count)==prior['render_hashes']
            parser=IntegratedParser(); run_id=repo.start(raw,parser.name,parser.version,parser.configuration())
            verified_path=store.resolve(db.source_for_run(raw,reader.info))
            extraction=[]
            def inputs():
                it=iter(reader.pages_with_detail(verified_path))
                while True:
                    start=perf_counter()
                    try:p,d=next(it)
                    except StopIteration:return
                    extraction.append(perf_counter()-start)
                    yield p,d,horizontal_fragments(d)
            t=perf_counter(); doc,issues,evidence=parser.parse(run_id,raw,pages,inputs()); parse_ms=1000*(perf_counter()-t)/count
            store.resolve(db.source_for_run(raw,reader.info))
            t=perf_counter(); final=repo.complete(doc,issues,evidence=evidence); save_ms=1000*(perf_counter()-t)/count
            assert not any(i.severity=='ERROR' for i in final) and repo.load(run_id)==doc
            t=perf_counter(); m=repo.load_evidence(run_id); verify_ms=1000*(perf_counter()-t)/count
            records=[json.loads(r) for r in evidence.pages]
            assert [r['detail_sha256'] for r in records]==prior['detail_hashes']
            raw_layout=hashlib.sha256(); semantic=hashlib.sha256()
            for p,r in zip(pages,records,strict=True):
                raw_layout.update(canonical([asdict(p),r['semantic']['physical']])+b'\n')
                semantic.update(canonical(r['semantic'])+b'\n')
            hierarchy_sha=sha({'nodes':m['nodes'],'pages':[r['semantic'] for r in records],'continuations':m['continuations'],'order_status':m['order_status']})
            expected_row=previous['hierarchy'][ident]
            assert raw_layout.hexdigest()==expected_row['raw_layout_sha256']
            assert semantic.hexdigest()==expected_row['semantic_sha256']
            assert hierarchy_sha==expected_row['hierarchy_sha256']
            assert len(m['nodes'])==len(doc.objects)+len(m['projection_omissions'])
            assert sum(len(p.blocks) for p in pages)==sum(n['source_kind']=='raw' for n in m['nodes'])
            by_page={p.number:{b.ordinal:b for b in p.blocks} for p in pages}
            for obj in doc.objects:
                location,=obj.locations
                if ':b' in obj.object_id:
                    ordinal,=location.block_ordinals
                    b=by_page[location.page][ordinal]
                    assert obj.text==b.text and location.bbox==b.bbox
            row={'id':ident,'pages':count,'raw_blocks':sum(len(p.blocks) for p in pages),
                 'nodes':len(m['nodes']),'projected':len(doc.objects),'omissions':len(m['projection_omissions']),
                 'render_checks':len(prior['render_hashes']),'legacy_status':prior['legacy_status'],
                 'raw_layout_sha256':raw_layout.hexdigest(),'semantic_sha256':semantic.hexdigest(),'hierarchy_sha256':hierarchy_sha,
                 'detail_hashes_equal':True,'raw_hashes_equal':True,'legacy_doc_equal':True,
                 'before_extraction_ms_per_page':prior['extraction_ms_per_page'],
                 'after_extraction_ms_per_page':1000*sum(extraction)/count,'parse_ms_per_page':parse_ms,
                 'save_ms_per_page':save_ms,'verify_ms_per_page':verify_ms,
                 'evidence_bytes':len(evidence.manifest.encode())+sum(len(s.encode()) for s in evidence.pages)}
            with db.connect() as c:
                assert c.execute('PRAGMA integrity_check').fetchone()==('ok',)
                assert c.execute('PRAGMA foreign_key_check').fetchall()==[]
        rows.append(row);print(mode,ident,flush=True)
    result={'mode':mode,'papers':rows,'peak_process_rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'database_bytes':(work/'research.sqlite3').stat().st_size}
    if mode=='baseline':result['legacy_tables']=table_hashes(db)
    else:
        current=table_hashes(db)
        assert all(current[t]==previous['legacy_tables'][t] for t in ('sources','runs','pages','blocks'))
        result['raw_tables_unchanged']=True
        with db.connect() as c:
            ids=tuple(r['legacy_run'] for r in previous['papers'])
            for table,key in (('structure_runs','id'),('document_objects','structure_run_id'),('source_locations','structure_run_id')):
                assert sha(c.execute(f'SELECT * FROM {table} WHERE {key} IN ({",".join("?" for _ in ids)}) ORDER BY rowid',ids).fetchall())==previous['legacy_tables'][table]
        result['legacy_structure_tables_unchanged']=True
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('mode',choices=('baseline','integrated'));p.add_argument('pdf_root',type=Path);p.add_argument('workspace',type=Path);p.add_argument('manifest',type=Path);p.add_argument('output',type=Path);p.add_argument('--baseline',type=Path);p.add_argument('--hierarchy',type=Path);a=p.parse_args()
    previous=json.loads(a.baseline.read_text()) if a.baseline else None
    if previous is not None:previous['hierarchy']={r['id']:r for r in json.loads(a.hierarchy.read_text()) if r['reader']=='PyMuPDF'}
    result=run(a.mode,a.pdf_root,a.workspace,json.loads(a.manifest.read_text()),previous)
    with a.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
