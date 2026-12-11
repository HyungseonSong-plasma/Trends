"""Source-only reviewer packet; separately trace observed equation misses."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from verification.reference_localization import ROOT,FOLDER,load,pin,need,valid_box,iou,match,KINDS,validate
from verification.reference_expansion import EXPANSION,MANIFEST,validate_expansion

REVIEW=ROOT/'rev04e04c'

def dump(path,obj):
    with path.open('x',encoding='utf-8') as f:
        json.dump(obj,f,sort_keys=True,indent=2,ensure_ascii=False,allow_nan=False)
        f.write('\n')

def inputs():
    manifest=load(MANIFEST); pp=load(FOLDER/'annotation_plan.json'); pilot=load(FOLDER/'reference_draft.json')
    ep=load(EXPANSION/'annotation_plan.json'); expanded=load(EXPANSION/'reference_draft.json')
    validate(pp,pilot,manifest);validate_expansion(ep,expanded,manifest,pilot)
    return manifest,sorted(pilot['pages']+expanded['pages'],key=lambda p:(p['id'],p['page']))

def packet():
    manifest,pages=inputs()
    sources={r[0]:r for r in manifest['papers']}
    return {'schema_version':'1.0','revision':'REV-04E-04C',
        'status':'PENDING_EXTERNAL_REVIEW','reviewer':None,
        'draft_pins':{'pilot':pin(FOLDER/'reference_draft.json'),'expansion':pin(EXPANSION/'reference_draft.json')},
        'coordinate_frame':'visible page top-left; integer thousandths; PDF page index starts at 1',
        'pages':[{'paper':p['id'],'filename':sources[p['id']][1],'sha256':p['sha256'],'page':p['page'],
          'visible_page_points':p['visible_page_points'],'rotation':p['rotation'],
          'objects':[{**o,'decision':'PENDING','proposed_kind':None,'proposed_label':None,'proposed_bbox':None,'reason':None} for o in p['objects']],
          'scopes':[{'kind':k,'draft_coverage':p['coverage'][k],'decision':'PENDING','missing_objects':[],'reason':None} for k in KINDS]}
          for p in pages]}

def validate_packet(value):
    need(value==packet(),'Packet differs from frozen source-only pending template')

def intersection(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))

def normalize(box,w,h):
    return [1000*box[0]/w,1000*box[1]/h,1000*box[2]/w,1000*box[3]/h]

def observed_category(candidate_overlap,seed_overlap,text_overlap):
    if candidate_overlap:return 'CANDIDATE_INTERSECTION'
    if seed_overlap:return 'SEED_INTERSECTION_WITHOUT_CANDIDATE_INTERSECTION'
    if text_overlap:return 'RAW_TEXT_INTERSECTION_WITHOUT_SEED'
    return 'NO_RAW_TEXT_INTERSECTION'

# Reproduce the current predicate features, not an alternative scientific oracle.
NUMBER=re.compile(r'\(\d+[a-z]?\)\s*$')
WORD=re.compile(r'[^\W\d_]{3,}',re.UNICODE)
def features(text):
    t=text.strip()
    return {'number_suffix':bool(NUMBER.search(t)),'math_marker':any(c in t for c in '=∑∫≤≥'),
            'word_count':len(WORD.findall(t))}

def trace(pdf_root):
    from document.integrated_parser import IntegratedParser
    from document.scientific_objects import extract_scientific_objects
    from reader.pdf_reader import PDFReader,horizontal_fragments
    manifest,pages=inputs()
    baseline=load(EXPANSION/'result.json')['localization']
    baseline_rows={(r['paper'],r['page']):r for r in baseline['rows'] if r['kind']=='equation'}
    sources={r[0]:r for r in manifest['papers']}
    rows=[];active=None
    for p in pages:
        ident,n=p['id'],p['page'];old=baseline_rows[ident,n]
        if not old['unmatched_references']:continue
        if active!=ident:
            _,name,role,count,size,sha=sources[ident];path=pdf_root/name
            need(path.stat().st_size==size and pin(path)==sha,'PDF identity mismatch')
            parser=IntegratedParser()
            raw_inputs=tuple((r,d,horizontal_fragments(d)) for r,d in PDFReader().pages_with_detail(path))
            raw=tuple(r for r,_,_ in raw_inputs)
            need(len(raw)==count,'Page count mismatch')
            doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,raw_inputs)
            result=extract_scientific_objects(doc,raw,parser.configuration(),e)
            snapshot=e.verify(doc,raw,parser.configuration(),_snapshot=True)
            active=ident
        page=next(r for r in raw if r.number==n)
        x0,y0,x1,y1=page.geometry.cropbox;w=x1-x0;h=y1-y0
        need(page.geometry.rotation==p['rotation']==0 and [w,h]==p['visible_page_points'],'Frame mismatch')
        record=snapshot.pages[raw.index(page)]
        labels={b['ordinal']:b for b in record['semantic']['blocks']}
        continuations=[r for r in snapshot.manifest['continuations'] if r['page']==n and r['kind']=='equation']
        seeds={i for r in continuations for i in r['blocks']}|{i for i,b in labels.items() if b['kind']=='equation'}
        candidates=[{'object_id':f'{ident}-equation-{i}','bbox':normalize(o.bbox,w,h),'status':o.status}
                    for i,o in enumerate(result.equations) if o.page==n]
        need(candidates==old['candidates'],'Baseline candidate drift')
        refs=[o for o in p['objects'] if o['kind']=='equation']
        matching=match(refs,candidates)
        need(matching['unmatched_references']==old['unmatched_references'],'Baseline match drift')
        for ref in refs:
            if ref['object_id'] not in old['unmatched_references']:continue
            box=ref['bbox'];raw_hits=[];line_hits=[]
            for b in page.blocks:
                bb=normalize(b.bbox,w,h)
                if b.kind!='text' or not valid_box(bb) or not intersection(box,bb):continue
                raw_hits.append({'ordinal':b.ordinal,'bbox':bb,'iou':round(iou(box,bb),6),
                                 'semantic_kind':labels[b.ordinal]['kind'],'semantic_reason':labels[b.ordinal]['reason'],
                                 'equation_seed':b.ordinal in seeds,**features(b.text or '')})
            for bi,block in enumerate(record['detail']['blocks']):
                for li,line in enumerate(block.get('lines',())):
                    bb=normalize(line['bbox'],w,h)
                    if not valid_box(bb) or not intersection(box,bb):continue
                    text=''.join(ch['c'] for span in line['spans'] for ch in span['chars'])
                    line_hits.append({'native_ref':[bi,li],'bbox':bb,'iou':round(iou(box,bb),6),**features(text)})
            hits=[{**c,'iou':round(iou(box,c['bbox']),6)} for c in candidates if intersection(box,c['bbox'])]
            rows.append({'reference_id':ref['object_id'],'paper':ident,'page':n,'label':ref['label'],
                         'reference_bbox':box,'category':observed_category(bool(hits),any(b['equation_seed'] for b in raw_hits),bool(raw_hits)),
                         'raw_text_intersections':raw_hits,'native_line_intersections':line_hits,
                         'candidate_intersections':hits,'equation_continuations':[list(r['blocks']) for r in continuations],
                         'raw_sha256':record['raw_sha256'],'detail_sha256':record['detail_sha256']})
    expected={i for r in baseline_rows.values() for i in r['unmatched_references']}
    need(len(rows)==len(expected)==21 and {r['reference_id'] for r in rows}==expected,'Incomplete trace')
    return {'scope':'geometric intersection diagnostics against draft; not established causal proof',
            'baseline_result_sha256':pin(EXPANSION/'result.json'),'rows':rows,
            'categories':dict(sorted(Counter(r['category'] for r in rows).items())),
            'external_review':'NOT_EVALUATED','acceptance':'NOT_EVALUATED'}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('pdf_root',type=Path);p.add_argument('--packet',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    validate_packet(load(a.packet))
    r=trace(a.pdf_root);dump(a.output,r)
    print(json.dumps(r,sort_keys=True,allow_nan=False))

if __name__=='__main__':main()
