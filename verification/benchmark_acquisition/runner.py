"""Acquire pinned public benchmark bytes without running a detector."""
import argparse,csv,hashlib,json,re,time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request,urlopen
import pymupdf
from verification.reference_localization import ROOT,load,pin,need

FOLDER=ROOT/'rev04e05z_r1d1'
PLAN=FOLDER/'acquisition_plan.json'
def blob_sha(data):
    return hashlib.sha1(('blob '+str(len(data))+'\0').encode()+data).hexdigest()
def verify_bytes(data,spec):
    need(len(data)==spec['bytes'] and blob_sha(data)==spec['git_blob_sha1'],'Git blob mismatch: '+spec['path'])
def download(url,limit=30_000_000):
    for attempt in range(3):
        try:
            with urlopen(Request(url,headers={'User-Agent':'Trends-research-benchmark-acquisition/1.0'}),timeout=45) as response:
                data=response.read(limit+1)
                if len(data)>limit:raise ValueError('Download exceeds byte limit')
                return data
        except Exception:
            if attempt==2:raise
            time.sleep(1+attempt)
def fetch_pinned(root,group):
    def one(spec):
        url='https://raw.githubusercontent.com/'+group['repo']+'/'+group['commit']+'/'+spec['path']
        data=download(url,limit=spec['bytes'])
        verify_bytes(data,spec)
        path=root/spec['path'];path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('xb') as stream:stream.write(data)
        return {**spec,'sha256':hashlib.sha256(data).hexdigest()}
    with ThreadPoolExecutor(max_workers=8) as pool:return list(pool.map(one,group['files']))
def pdf_info(path):
    with pymupdf.open(path) as doc:
        need(doc.is_pdf and not doc.needs_pass and len(doc)>0,'Invalid PDF')
        pages=[]
        for p in doc:
            n=sum(len(s['chars']) for b in p.get_text('rawdict',flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)['blocks'] for l in b.get('lines',[]) for s in l['spans'])
            pages.append({'page':p.number+1,'width':p.rect.width,'height':p.rect.height,'rotation':p.rotation,'native_chars':n})
        return pages
def gt_counts(data):
    need(isinstance(data,list),'Unexpected gold root')
    types=Counter()
    for x in data:
        need(isinstance(x,dict) and isinstance(x.get('type'),str) and isinstance(x.get('data'),str),'Unexpected gold item')
        types[x['type']]+=1
    return dict(types)
def synthetic(root,group):
    files=fetch_pinned(root,group)
    base=root/'data/2026-q1-formulas-only'
    pdfs={p.stem:p for p in (base/'pdfs').glob('*.pdf')}
    gt={p.stem:p for p in (base/'ground_truth').glob('*.json')}
    need(set(pdfs)==set(gt)=={f'{i:03d}' for i in range(100)},'Pair scope drift')
    license=(root/'LICENSE').read_text();need('CC BY-SA 4.0' in license,'License drift')
    docs=[];counts=Counter();splits={}
    for ident in sorted(pdfs):
        info=pdf_info(pdfs[ident]);types=gt_counts(load(gt[ident]))
        role='development' if int(ident)<80 else 'reserved_test'
        counts.update(types);s=splits.setdefault(role,Counter());s.update(types);s.update({'documents':1,'pages':len(info),'native_text_pages':sum(p['native_chars']>0 for p in info)})
        docs.append({'id':ident,'role':role,'pages':len(info),'native_text_pages':sum(p['native_chars']>0 for p in info),'pdf_sha256':pin(pdfs[ident]),'gold_sha256':pin(gt[ident]),'gold_counts':types})
    return {'status':'ACQUIRED_PINNED_PAIRS_NO_GEOMETRY_GOLD','repo':group['repo'],'commit':group['commit'],'files_verified':len(files),
        'bytes_verified':sum(x['bytes'] for x in files),'documents':len(docs),'pages':sum(x['pages'] for x in docs),
        'native_text_pages':sum(x['native_text_pages'] for x in docs),'gold_counts':counts,'splits':splits,
        'files':files,'document_inventory':docs,'localization_ready':False,'data_license':'CC BY-SA 4.0','raw_data_redistributed':False}
def csv_rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return [r for r in csv.reader(f) if r and any(x.strip() for x in r)]
def tfd(root,group):
    files=fetch_pinned(root,group)
    base=root/'TFD-ICDAR2019v2'
    dimensions={}
    for line in (base/'file_sizes').read_text().splitlines():
        m=re.search(r'([^/\s]+)/([0-9]+)\.png:\s+PNG image data,\s+(\d+) x (\d+)',line)
        if m:dimensions[(m[1],int(m[2]))]=(int(m[3]),int(m[4]))
    docs=[]
    for spec in group['docs']:
        ident=spec['id'];chars=csv_rows(base/'Train/char_gt'/f'{ident}.char');math=csv_rows(base/'Train/math_gt'/f'{ident}.csv')
        schemas=Counter(len(r) for r in chars);cats=Counter(r[5] for r in chars if len(r)==7)
        pages=sorted({int(r[0]) for r in chars})
        row={'id':ident,'source_url':spec['url'],'character_rows':len(chars),'region_rows':len(math),
            'character_column_counts':{str(k):v for k,v in schemas.items()},'seven_column_categories':cats,
            'relation_columns_present_in_seven_column_rows':False,'annotated_pages':len(pages),
            'annotation_dimensions':[{'page':n+1,'pixels':dimensions.get((ident,n+1))} for n in pages],
            'coordinate_alignment':'NOT_VERIFIED'}
        try:
            data=download(spec['url']);path=root/(ident+'.pdf');path.write_bytes(data)
            info=pdf_info(path)
            row.update({'status':'PDF_ACQUIRED_ALIGNMENT_PENDING','pdf_sha256':pin(path),'pdf_bytes':len(data),'pdf_pages':len(info),
                'native_text_pages':sum(p['native_chars']>0 for p in info),'native_chars':sum(p['native_chars'] for p in info),'page_info':info,
                'page_count_matches':pages==list(range(len(info))),
                'aspect_ratio_relative_errors':[abs((p['width']/p['height'])/(dimensions[(ident,p['page'])][0]/dimensions[(ident,p['page'])][1])-1) for p in info if (ident,p['page']) in dimensions]})
        except Exception as e:
            row.update({'status':'PDF_ACQUISITION_BLOCKED','error_type':type(e).__name__,'error':str(e)[:300]})
        docs.append(row)
    return {'status':'RESEARCH_ONLY_PILOT_NOT_ADOPTED','repo':group['repo'],'commit':group['commit'],'files_verified':len(files),'files':files,'documents':docs,
        'license_review':'NONCOMMERCIAL_RESTRICTIONS_PERMISSION_REQUIRED_BEFORE_COMMERCIAL_ADOPTION','localization_ready':False,'raw_data_redistributed':False}
def run(root):
    start=time.perf_counter();plan=load(PLAN)
    sr=root/'synthetic';tr=root/'tfd';sr.mkdir(parents=True);tr.mkdir()
    s=synthetic(sr,plan['synthetic'])
    try:t=tfd(tr,plan['tfd'])
    except Exception as e:t={'status':'ANNOTATION_ACQUISITION_BLOCKED','error_type':type(e).__name__,'error':str(e)[:300],'localization_ready':False}
    return {'revision':plan['revision'],'plan_sha256':pin(PLAN),'synthetic':s,'tfd':t,'elapsed_seconds':time.perf_counter()-start,
        'detector_evaluation':'NOT_EVALUATED','test_inference':False,'machine_learning':'DEFERRED','final_holdout':'NOT_EVALUATED','default_changed':False}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('temporary_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run(a.temporary_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    summary={**r,'synthetic':{k:v for k,v in r['synthetic'].items() if k not in ('files','document_inventory')},'tfd':{k:v for k,v in r['tfd'].items() if k!='files'}}
    print(json.dumps(summary,sort_keys=True))
    print(json.dumps({'synthetic_inventory':r['synthetic']['document_inventory'],'verified_file_sha256':{v['path']:v['sha256'] for v in r['synthetic']['files']},'tfd_file_sha256':{v['path']:v['sha256'] for v in r['tfd'].get('files',[])}},sort_keys=True))
if __name__=='__main__':main()
