"""Execute frozen, synthetic meta-verification cases against actual inspectors."""
import argparse
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from architecture_current import inspect
from independence import local_dependency_flags
from quality_specification import validate_policy, validate_results, fingerprint, POLICY
from execution import valid_case_ids
from adequacy import classify_mutant
from conformance import load
from versioning import artifact, digest

PLAN = 'knowledgeGraph/quality/cq_rev05c/fault_plan.json'
REGISTRY = 'knowledgeGraph/quality/cq_rev05c/inspector_inventory.json'
TARGETS = ('architecture.py','architecture_current.py','independence.py',
           'quality_specification.py','execution.py','adequacy.py','conformance.py','versioning.py')

def write(root, name, value):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(value, encoding='utf-8')
    return p

def architecture(root, fixture):
    # Explicit fixture topology, not derived from the target's registry.
    for p in ('collection','core','reader','document','storage'):
        write(root,p+'/__init__.py','')
        write(root,p+'/contracts.py','')
    for name in ('fine_geometry_candidate','graphics_candidate','metadata_candidate',
                 'reader_candidate','render_candidate','text_candidate','physical_coordinates','text_grouping'):
        write(root,'verification/'+name+'.py','')
    write(root,'reader/geometry.py','')
    write(root,'document/validation.py','')
    write(root,'document/evidence.py','')
    write(root,'cli.py','from document.contracts import X\n')
    packaging='[tool.setuptools]\npy-modules = ["cli"]\n[tool.setuptools.packages.find]\ninclude = ["collection","core","reader","document","storage"]\n'
    write(root,'pyproject.toml',packaging)
    if fixture == 'development_import':
        write(root,'document/contracts.py','import code_quality.review\n')
    elif fixture == 'cycle':
        write(root,'document/contracts.py','from . import evidence\n')
        write(root,'document/evidence.py','from . import contracts\n')
    elif fixture == 'packaging_drift':
        write(root,'pyproject.toml',packaging.replace('["cli"]','["cli","extra"]'))
    elif fixture == 'candidate_private_import':
        write(root,'verification/reader_candidate.py','import document.evidence\n')
    elif fixture == 'engine_boundary':
        write(root,'document/contracts.py','import pymupdf\n')
    elif fixture != 'clean':
        raise RuntimeError('Unknown architecture fixture')
    r=inspect(root)
    return ('ACCEPT' if r['status']=='PASS' else 'REJECT'), r['errors']

def dependency(root, fixture):
    sources={
        'pure':'def ref(x): return x+1\n',
        'direct':'from target import f\n',
        'transitive':'import helper\n',
        'relative':'from .helper import f\n',
        'dynamic':'import importlib\nmod=importlib.import_module("target")\n',
        'aliased_dynamic':'from importlib import import_module as load_module\nmod=load_module("target")\n',
        'aliased_builtin':'from builtins import __import__ as load_module\nmod=load_module("target")\n',
    }
    write(root,'oracle.py',sources[fixture])
    write(root,'target.py','def f(x): return x+1\n')
    write(root,'helper.py','from target import f\n')
    flags=local_dependency_flags(root,'oracle.py','target')
    label={'LOCAL_TARGET_DEPENDENCY_REVIEW':'FLAG_TARGET','RELATIVE_IMPORT_REVIEW':'FLAG_RELATIVE',
           'DYNAMIC_DEPENDENCY_REVIEW':'FLAG_DYNAMIC'}
    selected=[label[x] for x in flags if x in label]
    return (selected[0] if len(selected)==1 else 'NO_FLAG' if not flags else 'OTHER_FLAGS'),flags

def policy_case(root, fixture, policy, inventory):
    if fixture=='historical_binding':
        policy['criteria'][0]['inspector']='review.py'
    elif fixture=='invalid_inventory_state':
        item=next(x for x in inventory['inspectors'] if x['path']=='conformance.py')
        item['applicability']='UNREGISTERED_STATE'
    elif fixture=='numeric_principles':
        policy['principles']['no_silent_pass']=1
    elif fixture=='duplicate_criterion':
        policy['criteria'].append(copy.deepcopy(policy['criteria'][0]))
    elif fixture!='clean':
        raise RuntimeError('Unknown policy fixture')
    try:
        validate_policy(policy,inventory)
    except ValueError as exc:
        return 'REJECT',[str(exc)]
    return 'ACCEPT',[]

def evidence(root, fixture, policy, inventory):
    plan={'schema_version':'1.0','revision':'SYNTHETIC','scope':'meta fixture',
          'policy_sha256':fingerprint(policy),'decisions':[
            {'criterion_id':c['id'],'criterion_version':c['version'],'applicability':'APPLICABLE',
             'reason':'synthetic control','approval_ref':None} for c in policy['criteria']]}
    bindings={k:k+'.json' for k in ('target_sha256','inspector_sha256','environment_sha256','case_sha256','fixture_sha256')}
    context={}
    for k,p in bindings.items():
        write(root,p,'manifest '+k)
        context[k]=artifact(root,p)['sha256']
    context.update(policy_sha256=fingerprint(policy),plan_sha256=fingerprint(plan))
    ref=write(root,'architecture.json','synthetic architecture evidence')
    row={'criterion_id':'QA-02-001','criterion_version':1,'run_id':'synthetic-run','context':dict(context),
         'status':'PASS','reason':'synthetic meta fixture','evidence':[{'kind':'architecture_report','path':ref.name,'sha256':artifact(root,ref.name)['sha256']}]}
    if fixture=='tampered_artifact':
        ref.write_text('modified')
    elif fixture=='stale_context':
        row['context']['target_sha256']='f'*64
    elif fixture=='missing_artifact':
        ref.unlink()
    elif fixture=='duplicate_snapshot_alias':
        bindings['fixture_sha256']='./'+bindings['case_sha256']
        context['fixture_sha256']=context['case_sha256']
        row['context']=dict(context)
    elif fixture=='unimplemented_pass':
        row['criterion_id']='QA-07-001'
    elif fixture!='clean':
        raise RuntimeError('Unknown evidence fixture')
    try:
        r=validate_results([row],policy,inventory,plan,context,root,bindings)
    except ValueError as exc:
        return 'REJECT',[str(exc)]
    if r['gate_status']!='NOT_EVALUATED':
        return 'UNEXPECTED_GATE_DECISION',[]
    return 'ACCEPT',[]

def execution_case(fixture):
    counts=dict(tests=2,failures=0,errors=0,skipped=0,expected_failures=0,unexpected_successes=0)
    ids={'clean':['T.a','T.b'],'duplicate_case_ids':['T.a','T.a'],'wrong_case_count':['T.a']}[fixture]
    return ('ACCEPT' if valid_case_ids(ids,counts) else 'REJECT'),[]

def mutation_case(fixture):
    counts=dict(tests=2,failures=0,errors=0,skipped=0,expected_failures=0,unexpected_successes=0)
    base={'execution_status':'PASS','input_mutation':False,'case_ids':['T.a','T.b'],'counts':counts}
    candidate=copy.deepcopy(base)
    if fixture=='killed':
        candidate['execution_status']='FAIL';candidate['counts']['failures']=1
    elif fixture=='different_case_ids':
        candidate['case_ids']=['T.a','T.c']
    elif fixture=='error_is_not_kill':
        candidate['execution_status']='ERROR';candidate['counts']['errors']=1
    elif fixture!='survived':
        raise RuntimeError('Unknown mutation fixture')
    return classify_mutant(base,candidate,'VALID'),[]

def run(root, plan):
    root=root.resolve()
    policy,inventory=load(root/POLICY),load(root/REGISTRY)
    if plan != load(root/PLAN):
        raise ValueError('Plan differs from frozen file')
    cases=plan['cases']
    ids=[c['id'] for c in cases]
    if plan['schema_version']!='1.0' or not ids or len(ids)!=len(set(ids)):
        raise ValueError('Invalid fault plan')
    criteria={c['id'] for c in policy['criteria']}
    if any(c['criterion'] not in criteria or c['kind'] not in ('normal','defect') for c in cases):
        raise ValueError('Unregistered criterion or case kind')
    rows=[]
    for case in cases:
        with TemporaryDirectory() as tmp:
            fixture_root=Path(tmp)
            adapter,fixture=case['adapter'],case['fixture']
            try:
                if adapter=='architecture': observed,detail=architecture(fixture_root,fixture)
                elif adapter=='dependency': observed,detail=dependency(fixture_root,fixture)
                elif adapter=='policy': observed,detail=policy_case(fixture_root,fixture,copy.deepcopy(policy),copy.deepcopy(inventory))
                elif adapter=='evidence': observed,detail=evidence(fixture_root,fixture,policy,inventory)
                elif adapter=='execution': observed,detail=execution_case(fixture)
                elif adapter=='mutation': observed,detail=mutation_case(fixture)
                else: raise RuntimeError('Unknown adapter')
            except Exception as exc:
                observed,detail='ERROR',[type(exc).__name__+': '+str(exc)]
            match=observed==case['expected']
            if match: classification='MATCH'
            elif observed=='ERROR': classification='ERROR'
            elif case['kind']=='defect' and observed in ('ACCEPT','NO_FLAG','KILLED','SURVIVED'): classification='FALSE_NEGATIVE'
            elif case['kind']=='normal' and observed in ('REJECT','FLAG_TARGET','FLAG_RELATIVE','FLAG_DYNAMIC','OTHER_FLAGS'): classification='FALSE_POSITIVE'
            else: classification='MISMATCH'
            rows.append({**case,'observed':observed,'classification':classification,'detail':detail})
    return {'schema_version':'1.0','scope':'frozen synthetic cases only; no independent external adjudication',
            'plan_sha256':artifact(root,PLAN)['sha256'],'policy_sha256':artifact(root,POLICY)['sha256'],
            'inspector_sources':[artifact(root,'code_quality/'+name) for name in TARGETS],
            'runner_sha256':digest(Path(__file__).read_bytes()),'rows':rows,
            'counts':{k:sum(r['classification']==k for r in rows) for k in ('MATCH','FALSE_NEGATIVE','FALSE_POSITIVE','ERROR','MISMATCH')},
            'gate_status':'NOT_EVALUATED'}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--require-match',action='store_true')
    a=p.parse_args()
    report=run(a.root,load(a.root/PLAN))
    with a.output.open('x') as f: json.dump(report,f,indent=2,sort_keys=True,allow_nan=False)
    print(json.dumps(report,sort_keys=True))
    return int(a.require_match and report['counts']['MATCH']!=len(report['rows']))

if __name__=='__main__':
    raise SystemExit(main())
