"""Paired warm-up/repeated extraction profile, no label or holdout evaluation."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
from statistics import median, pstdev
from time import perf_counter
from reader.pdf_reader import PDFReader


def run(root, manifest):
    reader=PDFReader(); rows=[]
    for ident,name,_,role,n,size,expected in manifest['papers']:
        if role=='holdout': continue
        path=root/name
        if path.stat().st_size!=size or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('PDF identity mismatch')
        reader.detailed_layout(path,1)
        with closing(reader.pages_with_detail(path)) as it: next(it)
        samples={'before':[],'after':[]}
        for repeat in range(3):
            for mode in ('before','after') if repeat%2==0 else ('after','before'):
                t=perf_counter(); count=0
                if mode=='before':
                    for p in reader.pages(path):
                        reader.detailed_layout(path,p.number); count+=1
                else:
                    for p,detail in reader.pages_with_detail(path):count+=1
                assert count==n
                samples[mode].append(1000*(perf_counter()-t)/n)
        rows.append({'id':ident,'pages':n,'samples_ms_per_page':samples,
                     'median_ms':{k:median(v) for k,v in samples.items()},
                     'pstdev_ms':{k:pstdev(v) for k,v in samples.items()}})
    return rows


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('manifest',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    with a.output.open('x') as f:json.dump(run(a.root,json.loads(a.manifest.read_text())),f,indent=2);f.write('\n')
