"""Measure native primitive preservation on pinned exposed G1 PDFs."""
import argparse,json,time
from pathlib import Path
from collections import Counter
from dataclasses import asdict
import pymupdf
from document.native_geometry import center_inside
from verification.reference_localization import ROOT,load,pin,need
from verification.failure_audit.runner import stroke_intersects
from reader.pdf_reader import PDFReader
from .inventory import build,verify,statistics,hash_native

FOLDER=ROOT/'rev04e05z_r1b'
G1=ROOT/'rev04e05z_g1'
def run(root):
    start=time.perf_counter()
    plan=load(FOLDER/'evaluation_plan.json')
    audit=load(ROOT/'rev04e05z_r1/audit_result.json')
    need(pin(G1/'reference_draft.json')==audit['annotation_sha256'],'Reference drift')
    targets=[a for a in audit['audit_summary'] if a['stage']=='GENERATION']
    rows=[];checks=[];papers={}
    for ident,name,version,role,n,size,sha in load(G1/'manifest.json')['papers']:
        path=root/name;need(role=='generalization_check' and path.stat().st_size==size and pin(path)==sha,'PDF drift')
        totals=Counter();reasons=Counter();items=Counter()
        with pymupdf.open(path) as doc:
            need(len(doc)==n,'Page drift')
            for raw,detail in PDFReader().pages_with_detail(path):
                p=doc[raw.number-1];w=p.cropbox.width;h=p.cropbox.height
                drawings=p.get_drawings()
                inv=build(detail,drawings,w,h)
                need(verify(inv,detail,drawings,w,h),'Roundtrip drift')
                second=PDFReader._detail(p);other=p.get_drawings()
                need(inv.detail_sha256==hash_native(second) and inv.vector_sha256==hash_native(other),'Independent read drift')
                need(inv==build(second,other,w,h),'Determinism drift')
                stats=statistics(inv)
                for k in ('raw_chars','usable_nonspace_horizontal','spans','runs','excluded','vector_paths','degenerate_vector_paths'):totals[k]+=stats[k]
                reasons.update(stats['reasons']);items.update(stats['vector_items'])
                rows.append({'paper':ident,'page':raw.number,'pdf_sha256':sha,'geometry':asdict(raw.geometry),
                    'detail_sha256':inv.detail_sha256,'vector_sha256':inv.vector_sha256,
                    'inventory_sha256':hash_native(asdict(inv)),'statistics':stats})
                for a in targets:
                    if (a['paper'],a['page'])!=(ident,raw.number):continue
                    box=tuple(v*s/1000 for v,s in zip(a['reference_bbox'],(w,h,w,h)))
                    gs=[g for g in inv.glyphs if g.bbox and g.char and g.char.strip() and center_inside(box,g.bbox)]
                    paths=[v for v in inv.vectors if v.bbox is not None and stroke_intersects(box,v.bbox)]
                    need(len(gs)==a['geometry']['raw_inside_nonspace'],'Audit raw membership count drift')
                    need(sum(not g.reasons for g in gs)==a['geometry']['retained_inside_nonspace'],'Audit usable count drift')
                    need(len(paths)==a['geometry']['vector_paths_intersecting'],'Audit vector count drift')
                    checks.append({'reference_id':a['reference_id'],'raw_inside_nonspace':len(gs),'usable':sum(not g.reasons for g in gs),
                        'glyph_refs':[g.ref for g in gs],'vector_paths':[{'index':v.index,'seqno':v.seqno,'bbox':v.bbox,'kinds':v.kinds} for v in paths]})
        need(pin(path)==sha,'PDF mutated')
        papers[ident]={**dict(totals),'reasons':dict(reasons),'vector_items':dict(items),'pages':n}
    need(len(rows)==69 and len(checks)==6 and sum(x['usable'] for x in checks)==208,'Scope drift')
    total=Counter();reasons=Counter();items=Counter()
    for v in papers.values():
        total.update({k:n for k,n in v.items() if isinstance(n,int)})
        reasons.update(v['reasons']);items.update(v['vector_items'])
    return {'revision':plan['revision'],'scope':'EXPOSED_G1_SOURCE_INVENTORY_ONLY','plan_sha256':pin(FOLDER/'evaluation_plan.json'),
        'annotation_sha256':audit['annotation_sha256'],'pymupdf_version':pymupdf.VersionBind,
        'roundtrip_verified_pages':len(rows),'deterministic_pages':len(rows),'totals':{**dict(total),'reasons':dict(reasons),'vector_items':dict(items)},
        'paper_counts':papers,'audit_checks':checks,'page_inventory_sha256':[{'paper':r['paper'],'page':r['page'],'sha256':r['inventory_sha256']} for r in rows],
        'rows':rows,'elapsed_seconds':time.perf_counter()-start,'classification':'NOT_EVALUATED','recall':'NOT_EVALUATED',
        'machine_learning':'DEFERRED','holdout':'NOT_EVALUATED','default_changed':False}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,indent=2,sort_keys=True,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ('rows','audit_checks','page_inventory_sha256')},sort_keys=True))
    print(json.dumps({'audit_checks':[{'reference_id':x['reference_id'],'raw':x['raw_inside_nonspace'],'usable':x['usable'],'vector_paths':x['vector_paths']} for x in r['audit_checks']],
        'page_inventory_sha256':r['page_inventory_sha256']},sort_keys=True))
if __name__=='__main__':main()
