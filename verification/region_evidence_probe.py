"""Text-free source-bound region review and real-corpus coverage diagnostics."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from time import perf_counter
from verification.reference_localization import ROOT,load,pin,need,iou,valid_box
from verification.reference_review import inputs,normalize,intersection
from verification.equation_regression_trace import fraction

PLAN=ROOT/'rev04e05g'/'evaluation_plan.json'
BASELINE=ROOT/'rev04e05f'/'result.json'

def best(ref,observations):
    options=[{'layer':o['layer'],'index':o['index'],'kind':o['kind'],'geometry_kind':o['geometry_kind'],
        'iou':iou(ref,o['bbox']),'reference_coverage':fraction(ref,o['bbox']),
        'candidate_coverage':fraction(o['bbox'],ref)} for o in observations if o['bbox'] is not None and valid_box(o['bbox']) and intersection(ref,o['bbox'])>0]
    return max(options,key=lambda o:o['iou']) if options else None

def hit(x):return x is not None and x['iou']>=0.5

def validate_view(view,raw,record,sha,doc):
    need((view.raw_run_id,view.structure_run_id,view.page,view.raw_sha256,view.detail_sha256,view.record_sha256)==
        (doc.raw_run_id,doc.structure_run_id,raw.number,record['raw_sha256'],record['detail_sha256'],sha),'Region binding mismatch')
    actual={(o.layer,o.index):o for o in view.observations}
    sem=record['semantic'];labels={b['ordinal']:b for b in sem['blocks']}
    expected={}
    for b in raw.blocks:
        l=labels[b.ordinal]
        expected['RAW_BLOCK',b.ordinal]=(l['kind'],b.kind,tuple(b.bbox),l['reason'],(b.ordinal,),(),(),None)
    for p in sem['physical']['candidates']:
        expected['PHYSICAL_CANDIDATE',p['ordinal']]=('unknown',p['kind'],tuple(p['bbox']),'physical_geometry_only',tuple(p['block_ordinals']),(),(),p['region_ordinal'])
    for i,r in enumerate(sem['regions']):
        g=r['grid']
        expected['SEMANTIC_REGION',i]=(r['kind'],'text_grid' if g is not None else 'raw_region',tuple(r['bbox']),r['reason'],tuple(r['raw_ordinals']),
            tuple(tuple(tuple(f) for f in row) for row in g['rows']) if g is not None else (),tuple(r['caption_options']),None)
    need(len(actual)==len(view.observations) and actual.keys()==expected.keys(),'Missing or duplicate region identity')
    for k,fields in expected.items():
        o=actual[k]
        need((o.kind,o.geometry_kind,o.bbox,o.reason,o.raw_ordinals,o.fragment_rows,o.caption_options,o.parent_region_ordinal)==fields,'Region field drift')
    regions=[o for o in actual.values() if o.layer=='SEMANTIC_REGION' and o.geometry_status=='VALID']
    edges={(a.index,b.index):intersection(a.bbox,b.bbox) for i,a in enumerate(regions) for b in regions[i+1:] if intersection(a.bbox,b.bbox)>0}
    need({(e.left_index,e.right_index):e.area for e in view.overlaps}==edges and len(view.overlaps)==len(edges),'Overlap drift')

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.region_evidence import inspect_region_evidence
    manifest,refs=inputs();old=load(BASELINE)['trace']
    old_candidates=[r for r in old['unmatched'] if r['paper']=='P002' and r['page']==6]
    need(len(old_candidates)==12,'Frozen table trace drift')
    rows=[];papers=[];reaction_trace=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'PDF identity mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count drift')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();t=perf_counter();view=inspect_region_evidence(doc,raw,conf,e);elapsed=perf_counter()-t
        need(view==inspect_region_evidence(doc,raw,conf,e) and source()==before,'Nondeterminism or source mutation')
        snap=e.verify(doc,raw,conf,_snapshot=True);counts=Counter();edges=0
        for v,p,r,s in zip(view,raw,snap.pages,snap.manifest['page_sha256'],strict=True):
            validate_view(v,p,r,s,doc);edges+=len(v.overlaps)
            counts.update((o.layer,o.kind) for o in v.observations)
            page=next((x for x in refs if x['id']==ident and x['page']==p.number),None)
            if page is None:continue
            x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame mismatch')
            observations=[{**asdict(o),'bbox':normalize(o.bbox,w,h) if o.geometry_status=='VALID' else None} for o in v.observations]
            sem=[o for o in observations if o['layer']=='SEMANTIC_REGION']
            raw_obs=[o for o in observations if o['layer']=='RAW_BLOCK']
            evaluations=[]
            for ref in page['objects']:
                k=ref['kind']
                if page['coverage'][k]!='COMPLETE':continue
                layer=raw_obs if k=='equation' else sem
                evaluations.append({'reference_id':ref['object_id'],'kind':k,'typed_best':best(ref['bbox'],[o for o in layer if o['kind']==k]),
                                    'all_best':best(ref['bbox'],layer)})
            rows.append({'paper':ident,'filename':name,'page':p.number,'record_sha256':s,'references':page['objects'],
                         'coverage':page['coverage'],'observations':observations,'overlaps':[asdict(x) for x in v.overlaps],'evaluations':evaluations})
            if ident=='P002' and p.number==6:
                for c in old_candidates:
                    b=c['candidate']['bbox']
                    hits=[{'region_index':o['index'],'kind':o['kind'],'geometry_kind':o['geometry_kind'],
                           'reason':o['reason'],'candidate_coverage':fraction(b,o['bbox'])}
                           for o in sem if o['bbox'] is not None and valid_box(o['bbox']) and intersection(b,o['bbox'])>0]
                    reaction_trace.append({'candidate_id':c['candidate_id'],'bbox':b,'regions':hits})
        papers.append({'id':ident,'pages':count,'counts':[{'layer':a,'kind':b,'count':n} for (a,b),n in sorted(counts.items())],
                       'overlap_edges':edges,'inspection_wall_seconds':elapsed,'source_sha256':before})
    need(len(rows)==21 and len(reaction_trace)==12,'Incomplete review')
    summaries={}
    for k in ('equation','table','figure'):
        ev=[e for r in rows for e in r['evaluations'] if e['kind']==k]
        summaries[k]={'references':len(ev),'typed_geometry_hits':sum(hit(e['typed_best']) for e in ev),'all_geometry_hits':sum(hit(e['all_best']) for e in ev),
                      'any_intersection':sum(e['all_best'] is not None for e in ev)}
    return {'scope':'EXPLORATORY_REGION_COVERAGE_NOT_DETECTION_ACCURACY','approval':'NOT_EVALUATED',
            'plan_sha256':pin(PLAN),'baseline_sha256':pin(BASELINE),'papers':papers,'rows':rows,'summaries':summaries,'reaction_trace':reaction_trace}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    # Keep logs compact; full review artifact contains all text-free overlays.
    print(json.dumps({**r,'rows':[{'paper':x['paper'],'filename':x['filename'],'page':x['page'],'references':x['references'],'coverage':x['coverage'],'evaluations':x['evaluations'],'observations':x['observations'] if x['paper']=='P002' and x['page']==6 else [],'overlaps':x['overlaps'] if x['paper']=='P002' and x['page']==6 else []} for x in r['rows']]},sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
