"""Verify one pinned DocLayNet training shard and page-coordinate feasibility."""
import argparse,hashlib,io,json,math,time,subprocess
from collections import Counter
from pathlib import Path
import pymupdf
import numpy as np
from PIL import Image
import pyarrow.parquet as pq
from document.evidence import canonical,digest
from verification.reference_localization import ROOT,load,pin,need

FOLDER=ROOT/'rev04e05z_r1d2'
PLAN=FOLDER/'acquisition_plan.json'
def sha_file(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def envelope(poly):
    flat=[]
    def walk(xs):
        for v in xs:
            if isinstance(v,(tuple,list)):walk(v)
            elif isinstance(v,(float,int)) and math.isfinite(v):flat.append(v)
            else:raise ValueError('Invalid polygon coordinate')
    walk(poly)
    if len(flat)<6 or len(flat)%2:raise ValueError('Invalid polygon length')
    return (min(flat[::2]),min(flat[1::2]),max(flat[::2]),max(flat[1::2]))
def box_options(b,polygon,area,w,h):
    if len(b)!=4 or not all(math.isfinite(x) for x in b):raise ValueError('Invalid bbox')
    x,y,z,t=b;env=envelope(polygon);out={}
    for kind,q in (('xywh',(x,y,x+z,y+t)),('xyxy',(x,y,z,t))):
        if not (0<=q[0]<q[2]<=w and 0<=q[1]<q[3]<=h):continue
        a=(q[2]-q[0])*(q[3]-q[1])
        if max(abs(u-v) for u,v in zip(q,env))<=1 and abs(a-area)<=max(2,.01*area):
            out[kind]=q
    return out
def align(p,png,w,h):
    with Image.open(io.BytesIO(png)) as im:
        size=im.size;ref=np.asarray(im.convert('L').resize((256,256),Image.Resampling.BILINEAR),dtype=np.float64)
    scale=min(3.0,1024/max(p.rect.width,p.rect.height))
    pix=p.get_pixmap(matrix=pymupdf.Matrix(scale,scale),colorspace=pymupdf.csGRAY,alpha=False)
    rendered=Image.frombytes('L',(pix.width,pix.height),pix.samples)
    pred=np.asarray(rendered.resize((256,256),Image.Resampling.BILINEAR),dtype=np.float64)
    corr=float(np.corrcoef(ref.ravel(),pred.ravel())[0,1]) if ref.std()>0 and pred.std()>0 else None
    mae=float(np.abs(ref-pred).mean())
    return {'image_size':size,'matches_coco_dimensions':size==(w,h),'correlation':corr,'mae':mae,
        'pass':size==(w,h) and corr is not None and corr>=.90 and mae<=25}
def audit(row,index):
    m=row['metadata'];w=m['coco_width'];h=m['coco_height'];bs=row['bboxes'];cs=row['category_id'];ps=row['segmentation'];areas=row['area']
    need(len(bs)==len(cs)==len(ps)==len(areas),'Annotation count drift')
    reasons=[];boxes=[];modes=Counter();formula_indices=[i for i,c in enumerate(cs) if c==3]
    for i in formula_indices:
        try:
            opts=box_options(bs[i],ps[i],areas[i],w,h)
            if len(opts)!=1:reasons.append('FORMULA_BOX_CONVENTION_UNRESOLVED');continue
            kind,q=next(iter(opts.items()));modes[kind]+=1
            b=[round(v/s*1000) for v,s in zip(q,(w,h,w,h))]
            if not (0<=b[0]<b[2]<=1000 and 0<=b[1]<b[3]<=1000):reasons.append('NORMALIZED_BOX_INVALID');continue
            boxes.append({'annotation_index':i,'bbox':b,'native_image_bbox':q})
        except (TypeError,ValueError):reasons.append('FORMULA_BOX_INVALID')
    if len(modes)>1:reasons.append('MIXED_BOX_CONVENTIONS')
    pdf=row['pdf'];img=row['image']
    result={'row_index':index,'metadata':m,'formula_annotations':len(formula_indices),'box_modes':modes,
        'annotation_sha256':digest(canonical({'bboxes':bs,'category_id':cs,'segmentation':ps,'area':areas})),
        'pdf_sha256':hashlib.sha256(pdf).hexdigest(),'image_sha256':hashlib.sha256(img['bytes']).hexdigest()}
    with pymupdf.open(stream=pdf,filetype='pdf') as doc:
        if not doc.is_pdf or doc.needs_pass or len(doc)!=1:
            reasons.append('NOT_SINGLE_PAGE_PDF')
        else:
            p=doc[0];result['pdf_frame']={'width':p.rect.width,'height':p.rect.height,'rotation':p.rotation}
            native=sum(len(s['chars']) for b in p.get_text('rawdict',flags=pymupdf.TEXTFLAGS_RAWDICT&~pymupdf.TEXT_PRESERVE_IMAGES)['blocks'] for l in b.get('lines',[]) for s in l['spans'])
            result['native_chars']=native
            if not native:reasons.append('NO_NATIVE_TEXT')
            if p.rotation:reasons.append('ROTATED_PDF')
            if max(abs(p.rect.width/m['original_width']-1),abs(p.rect.height/m['original_height']-1))>.01:reasons.append('PDF_METADATA_FRAME_MISMATCH')
            a=align(p,img['bytes'],w,h);result['raster_alignment']=a
            if not a['pass']:reasons.append('RASTER_ALIGNMENT_FAILED')
    ready=not reasons and len(boxes)==len(formula_indices)
    result.update({'ready':ready,'reasons':sorted(set(reasons)),'formula_boxes':boxes if ready else []})
    return result
def run(root):
    start=time.perf_counter();plan=load(PLAN);src=plan['source'];root.mkdir(parents=True,exist_ok=False);path=root/'train.parquet'
    url='https://huggingface.co/datasets/'+src['dataset']+'/resolve/'+src['commit']+'/'+src['path']
    subprocess.run(['curl','--fail','--location','--retry','2','--connect-timeout','30','--max-time','360','--max-filesize',str(src['bytes']),url,'-o',str(path)],check=True)
    need(path.stat().st_size==src['bytes'] and sha_file(path)==src['sha256'],'Shard hash drift')
    p=pq.ParquetFile(path);counts=Counter();categories=Counter();classes=Counter();seen=set();sample=[];i=0
    # Read only training shard; sample order fixed independently of any detector.
    for batch in p.iter_batches(batch_size=8,columns=['image','bboxes','category_id','segmentation','area','metadata','pdf']):
        for row in batch.to_pylist():
            m=row['metadata'];cs=row['category_id'];classes.update(cs)
            category=m['doc_category'];categories[category]+=1;positive=3 in cs
            counts['rows']+=1;counts['formula_rows']+=positive
            page=m['page_hash']
            if page not in seen:
                seen.add(page);counts['unique_pages']+=1;counts['unique_formula_pages']+=positive
                key='selected_positive' if positive else 'selected_negative'
                limit=64 if positive else 16
                if counts[key]<limit:
                    sample.append(audit(row,i));counts[key]+=1
            else:counts['duplicate_page_rows']+=1
            i+=1
    need(i==p.metadata.num_rows,'Shard row drift')
    ready=[x for x in sample if x['ready']]
    result={'revision':plan['revision'],'scope':'OFFICIAL_TRAIN_ACQUISITION_PILOT','plan_sha256':pin(PLAN),'source':src,'shard_verified':True,
        'row_counts':counts,'category_counts':categories,'class_counts':{str(k):v for k,v in classes.items()},
        'sample_count':len(sample),'ready_pages':len(ready),'ready_formula_pages':sum(x['formula_annotations']>0 for x in ready),
        'ready_formula_regions':sum(x['formula_annotations'] for x in ready),'ready_zero_formula_pages':sum(not x['formula_annotations'] for x in ready),
        'reasons':dict(Counter(r for x in sample for r in x['reasons'])),'sample':sample,
        'detector_evaluation':'NOT_EVALUATED','test_inference':False,'final_holdout':'NOT_EVALUATED','machine_learning':'DEFERRED',
        'default_changed':False,'elapsed_seconds':time.perf_counter()-start}
    return result
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('temporary_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run(a.temporary_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!='sample'},sort_keys=True))
    print(json.dumps({'sample_pins':[{'row_index':x['row_index'],'pdf_sha256':x['pdf_sha256'],'annotation_sha256':x['annotation_sha256'],'image_sha256':x['image_sha256'],'ready':x['ready'],'formula_annotations':x['formula_annotations'],'reasons':x['reasons']} for x in r['sample']]},sort_keys=True))
if __name__=='__main__':main()
