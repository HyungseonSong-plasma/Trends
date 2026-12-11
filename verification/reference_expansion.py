"""Expanded source-only annotation diagnostics; never a scientific acceptance result."""
import argparse
import json
from pathlib import Path
from verification.reference_localization import (
    ROOT, FOLDER, KINDS, need, load, pin, valid_box,
    validate as validate_pilot, _evaluate_validated, summarize,
)

EXPANSION=ROOT/'rev04e04b'
MANIFEST=ROOT/'rev04c'/'corpus_subset.json'


def validate_expansion(plan,draft,manifest,pilot):
    need(plan['schema_version']==draft['schema_version']=='1.0','Unsupported contract')
    need(plan['revision']==draft['revision']=='REV-04E-04B','Wrong revision')
    need(draft['annotation_status']=='DRAFT_VISUAL' and draft['review_status']=='NOT_EVALUATED','Unapproved review status')
    need(plan['matching']['iou_threshold']==0.5,'Unexpected threshold')
    eligible={r[0]:r for r in manifest['papers'] if r[2] in ('regression','development')}
    expected={(r[0],p,r[5]) for r in eligible.values() for p in ((r[3]+3)//4,(3*r[3]+3)//4)}
    need(len(expected)==2*len(eligible),'Selection collisions')
    for source in (plan,draft):
        pages=source['pages']
        need(all(type(p['page']) is int for p in pages),'Invalid page identity')
        need(len(pages)==len(expected) and {(p['id'],p['page'],p['sha256']) for p in pages}==expected,'Expansion page scope mismatch')
    need(not {(p['id'],p['page']) for p in pilot['pages']} & {(p['id'],p['page']) for p in draft['pages']},'Pilot/expansion overlap')
    ids={o['object_id'] for p in pilot['pages'] for o in p['objects']}
    for p in draft['pages']:
        need(type(p['rotation']) is int and p['rotation']==0 and p['visible_page_points']==[612,792],'Unsupported frame')
        need(set(p['coverage'])==set(KINDS) and all(v in ('COMPLETE','PARTIAL','NOT_EVALUATED') for v in p['coverage'].values()),'Invalid coverage')
        for o in p['objects']:
            need(set(o)=={'object_id','kind','label','bbox'},'Invalid reference fields')
            oid=o['object_id']
            need(isinstance(oid,str) and oid.startswith(f"{p['id']}-p{p['page']}-") and oid not in ids,'Duplicate or invalid identity')
            ids.add(oid)
            need(o['kind'] in KINDS and p['coverage'][o['kind']]!='NOT_EVALUATED','Invalid kind or coverage')
            need(o['label'] is None or isinstance(o['label'],str),'Invalid label')
            need(valid_box(o['bbox']) and all(type(v) is int for v in o['bbox']),'Invalid bbox')


def grouped(rows):
    out={}
    for kind in KINDS:
        included=[r for r in rows if r['kind']==kind and r['evaluation']=='DRAFT_DIAGNOSTIC']
        counts={k:sum(r[k] for r in included) for k in ('tp','fp','fn')}
        out[kind]=summarize(counts)
        out[kind]['complete_page_scopes']=len(included)
    return out


def evaluate(pdf_root,plan,draft,manifest,pilot_plan,pilot):
    validate_pilot(pilot_plan,pilot,manifest)
    validate_expansion(plan,draft,manifest,pilot)
    all_pages=sorted(pilot['pages']+draft['pages'],key=lambda p:(p['id'],p['page']))
    report=_evaluate_validated(pdf_root,{'pages':all_pages},manifest)
    pilot_ids={(p['id'],p['page']) for p in pilot['pages']}
    pilot_rows=[r for r in report['rows'] if (r['paper'],r['page']) in pilot_ids]
    added_rows=[r for r in report['rows'] if (r['paper'],r['page']) not in pilot_ids]
    report['pilot_metrics']=grouped(pilot_rows)
    report['expansion_metrics']=grouped(added_rows)
    report['excluded_scopes']=[{'paper':r['paper'],'page':r['page'],'kind':r['kind'],'coverage':r['coverage']} for r in report['rows'] if r['evaluation']=='NOT_EVALUATED']
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    plan=EXPANSION/'annotation_plan.json';draft=EXPANSION/'reference_draft.json'
    pp=FOLDER/'annotation_plan.json';pd=FOLDER/'reference_draft.json'
    r=evaluate(a.pdf_root,load(plan),load(draft),load(MANIFEST),load(pp),load(pd))
    r.update(plan_sha256=pin(plan),reference_sha256=pin(draft),pilot_reference_sha256=pin(pd))
    # Pilot metric identity is a separate regression from the expanded evaluation.
    old=load(FOLDER/'result.json')['localization']['metrics']
    need(r['pilot_metrics']==old,'Frozen pilot metric drift')
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))

if __name__=='__main__':main()
