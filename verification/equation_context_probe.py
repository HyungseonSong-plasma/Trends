"""Compare D context prototype to the frozen A/C/D synthetic expectations."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from verification.equation_design_fixture import PLAN,fixture,validate,compare
from verification.reference_localization import load,pin,need

FOLDER=Path(__file__).resolve().parent/'rev04e05d'
STAGE=FOLDER/'stage_acceptance.json'
EXTRA=FOLDER.parent/'rev04e05c'/'grouping_cases.json'
CONTEXT=FOLDER/'context_cases.json'
C=FOLDER.parent/'rev04e05c'/'result.json'

def run():
    from document.equation_context import assess_grouped_equations
    from document.evidence import canonical,digest
    from document.equation_grouping import detect_grouped_equations
    plan=load(PLAN);validate(plan);extra=load(EXTRA);context=load(CONTEXT);stage=load(STAGE)
    # Reuse A's strict fixture validation, with an explicit revision adapter.
    validate({**extra,'revision':'REV-04E-05A'})
    validate({**context,'revision':'REV-04E-05A'})
    ids=[c['id'] for m in (plan,extra,context) for c in m['cases']]
    need(len(ids)==len(set(ids))==stage['required_count'],'Invalid stage case identity')
    old=load(C)['synthetic'];need(old['plan_sha256']==pin(PLAN) and old['extra_sha256']==pin(EXTRA),'C oracle drift')
    previous={r['id']:r['prototype'] for r in old['rows']}
    prior_rows={r['id']:r for r in old['rows']};c_api_matches=0
    rows=[]
    for matrix,frame in ((plan['cases'],plan['frame']),(extra['cases'],extra['frame']),(context['cases'],context['frame'])):
        for case in matrix:
            args=fixture(case,frame)
            def source():return digest(canonical([asdict(args[0]),[asdict(p) for p in args[1]],args[2],asdict(args[3])]))
            before=source()
            if case['id'] in prior_rows:
                c_out=detect_grouped_equations(*args)
                c_observed=[]
                for o in c_out:
                    exact=all([g.ref for g in p.glyphs]==[(p.line_ref[0],p.line_ref[1],0,i) for i in range(len(case['blocks'][p.line_ref[0]][p.line_ref[1]]['text']))] and p.text==case['blocks'][p.line_ref[0]][p.line_ref[1]]['text'] for p in o.parts)
                    c_observed.append({'label':o.label,'lines':[p.line_ref for p in o.parts],'status':o.status,'bbox':o.bbox,'exact_glyph_coverage':exact,'parts':[{'line_ref':p.line_ref,'role':p.role,'raw_ordinal_options':p.raw_ordinal_options} for p in o.parts]})
                # Compare decoded JSON values, preserving numeric equality (65 and 65.0).
                actual=json.loads(canonical(c_observed));expected=prior_rows[case['id']]['observed']
                need(actual==expected,f"C API output drift {case['id']}: {actual!r} != {expected!r}")
                c_api_matches+=1
            report=assess_grouped_equations(*args);out=report.candidates
            need(report==assess_grouped_equations(*args) and before==source(),'Source mutation or nondeterminism')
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
            reasons={a.reason for a in report.abstentions}
            rec=json.loads(args[3].pages[0])
            for a in report.abstentions:
                need(a.record_sha256==digest(args[3].pages[0]) and a.raw_sha256==rec['raw_sha256'] and a.detail_sha256==rec['detail_sha256'],'Abstention record pin mismatch')
                need(set(a.raw_block_ordinals)<={b.ordinal for b in args[1][0].blocks},'Invalid diagnostic raw reference')
                need(all(0<=i<len(rec['semantic']['regions']) for i in a.semantic_region_indices),'Invalid diagnostic region reference')
                need((a.status=='OBSERVED')==(a.disposition=='CONTEXT_OBSERVATION'),'Diagnostic status mismatch')
                for bi,li in (*a.line_refs,*a.evidence_line_refs):
                    need(0<=bi<len(case['blocks']) and 0<=li<len(case['blocks'][bi]),'Bad diagnostic ref')
            classification=compare(case,observed)
            if not set(case.get('required_reasons',()))<=reasons:
                classification='MISSING_DIAGNOSTIC'
            ident=case['id'];rows.append({'id':ident,'family':case['family'],'previous':previous.get(ident),
                'required':True,'prototype':classification,'observed':observed,
                'abstentions':[asdict(a) for a in report.abstentions]})
    main=[r for r in rows if r['id'].startswith('EQ')];additional=[r for r in rows if r['id'].startswith('GC')]
    return {'scope':'synthetic-only context detector; no corpus prototype run',
            'plan_sha256':pin(PLAN),'stage_sha256':pin(STAGE),'extra_sha256':pin(EXTRA),'context_sha256':pin(CONTEXT),'previous_result_sha256':pin(C),
            'counts':dict(sorted(Counter(r['prototype'] for r in main).items())),
            'extra_counts':dict(sorted(Counter(r['prototype'] for r in additional).items())),
            'context_counts':dict(sorted(Counter(r['prototype'] for r in rows if r['id'].startswith('DC')).items())),
            'required_count':sum(r['required'] for r in rows),'required_matches':sum(r['required'] and r['prototype']=='MATCH' for r in rows),
            'improved':[r['id'] for r in rows if r['previous'] is not None and r['previous']!='MATCH' and r['prototype']=='MATCH'],
            'regressed':[r['id'] for r in rows if r['previous']=='MATCH' and r['prototype']!='MATCH'],
            'c_api_matches':c_api_matches,
            'rows':rows,'default_changed':False,'external_review':'NOT_EVALUATED','acceptance':'NOT_EVALUATED'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run()
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
    return int(r['required_count']!=r['required_matches'])
if __name__=='__main__':raise SystemExit(main())
