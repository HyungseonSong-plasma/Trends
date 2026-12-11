"""Counterfactual table localization; review-only association never promoted."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from time import perf_counter
from verification.reference_localization import ROOT,load,pin,need,match,summarize,iou
from verification.reference_review import inputs,normalize,intersection
from verification.equation_regression_trace import fraction

FOLDER=ROOT/'rev04e05h'
PLAN=FOLDER/'evaluation_plan.json'
BASELINE=ROOT/'rev04e05g'/'result.json'

def pools(regions,alternatives,w,h):
    orig=[{'object_id':f'region-{r.index}','bbox':normalize(r.bbox,w,h)} for r in regions
          if r.kind=='table' and r.geometry_status=='VALID']
    by_id={r.index:r for r in regions}
    unique=[a for a in alternatives if a.disposition=='PROPOSE']
    extra=[{'object_id':f'alternative-{a.alternative_index}','bbox':normalize(by_id[a.alternative_index].bbox,w,h)} for a in unique]
    replaced={f'region-{a.anchor_index}' for a in unique}
    return {'original':orig,'replacement_if_promoted':[r for r in orig if r['object_id'] not in replaced]+extra,'additive_if_promoted':orig+extra}

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.region_association import inspect_region_associations
    from verification.region_evidence_probe import validate_view
    manifest,pages=inputs();old=load(BASELINE)['diagnostic']
    old_papers={p['id']:p for p in old['papers']}
    rows=[];changes=[];papers=[];reactions=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'PDF mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count mismatch')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();need(before==old_papers[ident]['source_sha256'],'Source drift')
        t=perf_counter();reports=inspect_region_associations(doc,raw,conf,e);elapsed=perf_counter()-t
        need(reports==inspect_region_associations(doc,raw,conf,e) and source()==before,'Mutation or nondeterminism')
        snap=e.verify(doc,raw,conf,_snapshot=True);counts=Counter()
        for report,p,r,s in zip(reports,raw,snap.pages,snap.manifest['page_sha256'],strict=True):
            validate_view(report.evidence,p,r,s,doc)
            regions=[o for o in report.evidence.observations if o.layer=='SEMANTIC_REGION']
            by_id={o.index:o for o in regions}
            refpage=next((x for x in pages if x['id']==ident and x['page']==p.number),None)
            x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            for a in report.alternatives:
                counts[a.disposition]+=1
                anchor,alt=by_id[a.anchor_index],by_id[a.alternative_index]
                changes.append({'paper':ident,'page':p.number,'reviewed':refpage is not None,
                    **asdict(a),'anchor_bbox':normalize(anchor.bbox,w,h),'alternative_bbox':normalize(alt.bbox,w,h)})
            if refpage is None:continue
            need(p.geometry.rotation==0 and [w,h]==refpage['visible_page_points'],'Frame mismatch')
            if refpage['coverage']['table']!='COMPLETE':continue
            refs=[o for o in refpage['objects'] if o['kind']=='table']
            sets=pools(regions,report.alternatives,w,h)
            evaluated={k:{'candidates':v,**match(refs,v)} for k,v in sets.items()}
            rows.append({'paper':ident,'page':p.number,'references':refs,**evaluated})
            if ident=='P002' and p.number==6:
                for c in old['reaction_trace']:
                    b=c['bbox'];reactions.append({'id':c['candidate_id'],'original_overlap':max((fraction(b,o['bbox']) for o in sets['original']),default=0),
                        'proposed_overlap':max((fraction(b,o['bbox']) for o in sets['additive_if_promoted'] if o['object_id'].startswith('alternative-')),default=0)})
        papers.append({'id':ident,'pages':count,'counts':dict(counts),'wall_seconds':elapsed})
    need(len(rows)==21 and len(reactions)==12,'Scope mismatch')
    modes=('original','replacement_if_promoted','additive_if_promoted')
    metrics={k:summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}) for k in modes}
    need(metrics['original']['tp']==2 and metrics['original']['fn']==1,'Frozen table baseline drift')
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),'baseline_sha256':pin(BASELINE),
        'papers':papers,'changes':changes,'metrics':metrics,'rows':rows,'reaction_overlap':reactions,'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
