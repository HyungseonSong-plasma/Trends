"""Compare existing native adapter outcomes on fixed synthetic cases in two checkouts."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('checkout',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();sys.path.insert(0,str(a.checkout.resolve()))
    from document.equations import _glyphs
    from document.tables import _native as table_native
    from document.figures import _native as figure_native, _text_in
    def c(t='x',b=(1,2,3,4),o=(1,3)):return {'c':t,'bbox':b,'origin':o}
    def d(*chars):return {'blocks':[{'lines':[{'spans':[{'chars':chars}]}]}]}
    fixtures={
      'empty_detail':{'blocks':[]},'empty_line':{'blocks':[{'lines':[{'spans':[]}]}]},
      'multiple_blocks_spans':{'blocks':[{}, {'lines':[{'spans':[{'chars':[c('α'),c(' ')]},{'chars':[c('β')]}]},{'spans':[]}]},{'lines':[{'spans':[{'chars':[c('γ')]}]}]}]},
      'invalid_geometry':d(c('a'),c('b',(0,0,0,1)),c('c',(3,0,1,2)),c('d',(0,0,1)),c('e',(0,0,float('inf'),1)),c('f',(0,0,1,float('nan')))),
      'invalid_text':d(c(2),c(None),c(' '),c('z')),
      'invalid_origin':d(c('a'),c('b',o=(1,)),c('c',o=(1,float('inf')))),
      'missing_origin':d({'c':'x','bbox':(1,2,3,4)}),
      'missing_bbox':d({'c':'x','origin':(1,3)}),
      'invalid_only':d(c('x',(0,0,0,1))),
      'edge_center':d(c('a',(9,1,11,3)),c('b',(10,1,12,3)),c('c',(-1,1,1,3))),
    }
    def table(x):
        lines,invalid=table_native(x)
        return {'lines':[(k,v) for k,v in lines.items()],'invalid':invalid}
    def figure(x):
        lines=figure_native(x)
        return {'lines':lines,'text_in':[asdict(t) for t in _text_in((0,0,10,10),lines)]}
    rows=[]
    for ident,x in fixtures.items():
        outcomes={}
        for name,f in [('equation',lambda v:[asdict(g) for g in _glyphs(v)]),('table',table),('figure',figure)]:
            try:outcomes[name]={'value':f(x)}
            except (KeyError,TypeError,ValueError) as exc:outcomes[name]={'error_type':type(exc).__name__,'message':str(exc)}
        rows.append({'id':ident,'outcomes':outcomes})
    a.output.write_text(json.dumps(rows,sort_keys=True,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
if __name__=='__main__':main()
