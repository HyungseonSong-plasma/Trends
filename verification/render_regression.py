"""Render hashes for all original regression pages at 144 and 300 dpi."""
import argparse
import hashlib
import json
from pathlib import Path
from reader.pdf_reader import PDFReader


def run(root,manifest,dpi):
    reader=PDFReader();out={}
    for ident,name,_,role,count,size,digest in manifest['papers']:
        if role!='regression':continue
        path=root/name
        if path.stat().st_size!=size or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('PDF identity mismatch')
        out[ident]=[hashlib.sha256(reader.render(path,p,dpi=dpi)).hexdigest() for p in range(1,count+1)]
    return out


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('manifest',type=Path);p.add_argument('dpi',type=int);p.add_argument('output',type=Path);a=p.parse_args()
    with a.output.open('x') as f:json.dump(run(a.pdf_root,json.loads(a.manifest.read_text()),a.dpi),f,indent=2);f.write('\n')
