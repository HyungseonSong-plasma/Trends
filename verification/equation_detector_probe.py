"""Compare opt-in B prototype with the immutable A oracle and legacy baseline."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from verification.equation_design_fixture import PLAN,fixture,validate,compare
from verification.reference_localization import load,pin,need

STAGE=Path(__file__).resolve().parent/'rev04e05b'/'stage_acceptance.json'
BASELINE=PLAN.parent/'result.json'

def run():
    from document.equation_detector import detect_native_equations
    from document.evidence import canonical,digest
    plan=load(PLAN);validate(plan);stage=load(STAGE)
    required=set(stage['required_matches']);deferred=set(stage['deferred'])
    need(not required&deferred and required|deferred=={c['id'] for c in plan['cases']},'Invalid stage partition')
    old=load(BASELINE)['synthetic']
    need(old['plan_sha256']==pin(PLAN),'Legacy baseline oracle drift')
    by_id={r['id']:r for r in old['rows']};rows=[]
    for case in plan['cases']:
        args=fixture(case,plan['frame'])
        def source():return digest(canonical([asdict(args[0]),[asdict(p) for p in args[1]],args[2],asdict(args[3])]))
        before=source();result=detect_native_equations(*args)
        need(result==detect_native_equations(*args) and before==source(),'Nondeterminism or source mutation')
        observed=[]
        for o in result:
            bi,li=o.line_ref;line=case['blocks'][bi][li];refs=[g.ref for g in o.glyphs]
            exact=(refs==[(bi,li,0,i) for i in range(len(line['text']))] and
                   o.text==line['text'] and ''.join(g.text for g in o.glyphs)==line['text'])
            need(o.record_sha256==digest(args[3].pages[0]),'Result record pin mismatch')
            observed.append({'label':o.label,'lines':[o.line_ref],'status':o.status,'bbox':o.bbox,
                             'exact_glyph_coverage':exact,'raw_ordinal_options':o.raw_ordinal_options})
        classification=compare(case,observed)
        rows.append({'id':case['id'],'family':case['family'],'legacy':by_id[case['id']]['classification'],
                     'prototype':classification,'required_in_B':case['id'] in required,'observed':observed})
    return {'scope':'synthetic-only experimental line detector, no real corpus prototype run',
            'plan_sha256':pin(PLAN),'stage_sha256':pin(STAGE),'legacy_result_sha256':pin(BASELINE),
            'rows':rows,'counts':dict(sorted(Counter(r['prototype'] for r in rows).items())),
            'required_count':len(required),'required_matches':sum(r['required_in_B'] and r['prototype']=='MATCH' for r in rows),
            'improved':[r['id'] for r in rows if r['legacy']!='MATCH' and r['prototype']=='MATCH'],
            'regressed':[r['id'] for r in rows if r['legacy']=='MATCH' and r['prototype']!='MATCH'],
            'default_changed':False,'external_review':'NOT_EVALUATED','acceptance':'NOT_EVALUATED'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run()
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
    return int(r['required_count']!=r['required_matches'])

if __name__=='__main__':raise SystemExit(main())
