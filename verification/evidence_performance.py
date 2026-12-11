"""Paired scoped performance measurement, Linux CI, frozen trusted corpus only."""
import argparse
import gc
import hashlib
import json
from pathlib import Path
import resource
import statistics
import sys
import time

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('checkout',type=Path);p.add_argument('pdf_root',type=Path)
    p.add_argument('paper');p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    sys.path.insert(0,str(a.checkout.resolve()))
    from dataclasses import asdict
    from document.evidence import Evidence, canonical, digest
    from document.integrated_parser import IntegratedParser
    from document.scientific_objects import extract_scientific_objects
    from reader.pdf_reader import PDFReader, horizontal_fragments
    from unittest.mock import patch
    from contextlib import ExitStack
    import document.evidence as evidence_module
    import document.equations as equations
    import document.tables as tables
    import document.figures as figures
    rows=json.loads((a.checkout/'verification/rev04c/corpus_subset.json').read_text())['papers']
    ident,name,role,count,size,sha=next(r for r in rows if r[0]==a.paper)
    assert role in ('regression','development')
    path=a.pdf_root/name
    assert path.stat().st_size==size and hashlib.sha256(path.read_bytes()).hexdigest()==sha
    parser=IntegratedParser()
    inputs=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
    raw=tuple(p for p,_,_ in inputs);assert len(raw)==count
    doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inputs)
    del inputs;gc.collect()
    args=doc,raw,parser.configuration(),e
    source=digest(canonical([asdict(doc),asdict(e)]))
    times=[];cpu=[];hashes=[];rss_start=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    for _ in range(3):
        gc.collect();t=time.perf_counter();c=time.process_time()
        result=extract_scientific_objects(*args)
        times.append(time.perf_counter()-t);cpu.append(time.process_time()-c)
        hashes.append(digest(canonical(asdict(result))));del result
    rss_end=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    assert len(set(hashes))==1 and source==digest(canonical([asdict(doc),asdict(e)]))
    # Instrument after timing to avoid altering timed run.
    original=Evidence.verify;page=evidence_module.verify_page
    with ExitStack() as stack:
        full=stack.enter_context(patch.object(Evidence,'verify',autospec=True,side_effect=original))
        mocks=[stack.enter_context(patch.object(m,'verify_page',wraps=page))
               for m in (evidence_module,equations,tables,figures) if hasattr(m,'verify_page')]
        extract_scientific_objects(*args)
    out={'id':ident,'pages':count,'pdf_sha256':sha,'source_sha256':source,'result_sha256':hashes[0],
         'wall_seconds':times,'cpu_seconds':cpu,'median_wall_seconds':statistics.median(times),
         'median_cpu_seconds':statistics.median(cpu),'peak_rss_before_kib':rss_start,
         'peak_rss_after_kib':rss_end,'full_verifications':full.call_count,'page_verifications':sum(m.call_count for m in mocks)}
    a.output.write_text(json.dumps(out,sort_keys=True)+'\n')
    print(json.dumps(out,sort_keys=True))

if __name__=='__main__':main()
