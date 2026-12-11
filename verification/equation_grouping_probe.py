"""Compare grouped C prototype to frozen A and additional C expectations."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from verification.equation_design_fixture import PLAN,fixture,validate,compare
from verification.reference_localization import load,pin,need

FOLDER=Path(__file__).resolve().parent/'rev04e05c'
STAGE=FOLDER/'stage_acceptance.json'
EXTRA=FOLDER/'grouping_cases.json'
B=FOLDER.parent/'rev04e05b'/'result.json'

def run():
    from document.equation_grouping import detect_grouped_equations
    from document.evidence import canonical,digest
    plan=load(PLAN);validate(plan);extra=load(EXTRA);stage=load(STAGE)
    # Reuse A's strict fixture validation, with an explicit revision adapter.
    validate({**extra,'revision':'REV-04E-05A'})
    required=set(stage['required_matches']);deferred=set(stage['deferred'])
    need(not required&deferred and required|deferred=={c['id'] for c in plan['cases']},'Invalid stage partition')
    need(set(stage['additional_required'])=={c['id'] for c in extra['cases']} and not ({c['id'] for c in extra['cases']} & (required|deferred)),'Invalid extra cases')
    old=load(B)['synthetic'];need(old['plan_sha256']==pin(PLAN),'B oracle drift')
    previous={r['id']:r['prototype'] for r in old['rows']}
    rows=[]
    for matrix,frame in ((plan['cases'],plan['frame']),(extra['cases'],extra['frame'])):
        for case in matrix:
            args=fixture(case,frame)
            def source():return digest(canonical([asdict(args[0]),[asdict(p) for p in args[1]],args[2],asdict(args[3])]))
            before=source();out=detect_grouped_equations(*args)
            need(out==detect_grouped_equations(*args) and before==source(),'Source mutation or nondeterminism')
            observed=[];used=set()
            for o in out:
                lines=[];exact=True
                for p in o.parts:
                    bi,li=p.line_ref;t=case['blocks'][bi][li]['text']
                    refs=[g.ref for g in p.glyphs]
                    exact=exact and refs==[(bi,li,0,i) for i in range(len(t))] and p.text==t and ''.join(g.text for g in p.glyphs)==t
                    need(not used.intersection(refs),'Duplicate glyph ownership')
                    used.update(refs);lines.append(p.line_ref)
                need(o.record_sha256==digest(args[3].pages[0]),'Result record pin mismatch')
                observed.append({'label':o.label,'lines':lines,'status':o.status,'bbox':o.bbox,
                    'exact_glyph_coverage':exact,'parts':[{'line_ref':p.line_ref,'role':p.role,'raw_ordinal_options':p.raw_ordinal_options} for p in o.parts]})
            ident=case['id'];rows.append({'id':ident,'family':case['family'],'previous':previous.get(ident),
                'required':ident not in deferred,'prototype':compare(case,observed),'observed':observed})
    main=[r for r in rows if r['id'] in required|deferred];additional=[r for r in rows if r['id'] not in required|deferred]
    return {'scope':'synthetic-only grouped detector; no corpus prototype run',
            'plan_sha256':pin(PLAN),'stage_sha256':pin(STAGE),'extra_sha256':pin(EXTRA),'previous_result_sha256':pin(B),
            'counts':dict(sorted(Counter(r['prototype'] for r in main).items())),
            'extra_counts':dict(sorted(Counter(r['prototype'] for r in additional).items())),
            'required_count':sum(r['required'] for r in rows),'required_matches':sum(r['required'] and r['prototype']=='MATCH' for r in rows),
            'improved':[r['id'] for r in main if r['previous']!='MATCH' and r['prototype']=='MATCH'],
            'regressed':[r['id'] for r in main if r['previous']=='MATCH' and r['prototype']!='MATCH'],
            'rows':rows,'default_changed':False,'external_review':'NOT_EVALUATED','acceptance':'NOT_EVALUATED'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run()
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
    return int(r['required_count']!=r['required_matches'])
if __name__=='__main__':raise SystemExit(main())
