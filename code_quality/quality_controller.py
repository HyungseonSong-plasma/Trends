"""Execute fixed current inspections and generate a conservative evidence bundle."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import uuid

from conformance import load
from execution import environment, _CHILD, valid_case_ids, outcome
from versioning import artifact, canonical
from quality_specification import POLICY, fingerprint, validate_policy, validate_results
from quality_gate import evaluate

REGISTRY='knowledgeGraph/quality/cq_rev05d/inspector_inventory.json'
FIXTURE='sample_workspace/sources/p001/2612.01003v1.pdf'
FIXTURE_SHA='7088c2bfce9b37f4e5a27ac351ea74e374b70ad4a6166ef81ccbcdd9870f07b3'
READER=['verification.test_reader_candidate','verification.test_render_candidate','verification.test_graphics_candidate','verification.test_text_candidate','verification.test_text_grouping']

def write(root,name,value):
    p=root/name
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(canonical(value)+b'\n')
    return name

def tracked(root):
    p=subprocess.run(['git','ls-files','-z'],cwd=root,capture_output=True,check=True)
    names=[x.decode('utf-8') for x in p.stdout.split(b'\0') if x]
    if not names or len(names)!=len(set(names)):
        raise ValueError('Invalid tracked source inventory')
    return [artifact(root,n) for n in sorted(names)]

def run_check(root,out,name,args,env,suite=None,expected_count=None):
    stdout=name+'.stdout.log';stderr=name+'.stderr.log'
    row={'id':name,'command':args,'status':'ERROR','returncode':None}
    try:
        p=subprocess.run(args,cwd=root,env=env,capture_output=True,timeout=180)
        row['returncode']=p.returncode
        (out/stdout).write_bytes(p.stdout);(out/stderr).write_bytes(p.stderr)
        row['status']='PASS' if p.returncode==0 else 'FAIL'
        if suite:
            raw=load(out/suite)
            counts,ids=raw['counts'],raw['case_ids']
            row.update(counts=counts,case_ids=ids)
            row['status']=outcome(counts,p.returncode) if valid_case_ids(ids,counts) else 'ERROR'
            if row['status']=='PASS' and (counts['tests']!=expected_count or any(counts[k] for k in counts if k!='tests')):
                row['status']='FAIL'
    except (OSError,ValueError,TypeError,KeyError,subprocess.TimeoutExpired) as exc:
        row['status']='ERROR';row['reason']=type(exc).__name__+': '+str(exc)
        if not (out/stdout).exists(): (out/stdout).write_bytes(b'')
        if not (out/stderr).exists(): (out/stderr).write_bytes(b'')
    row['logs']=[artifact(out,stdout),artifact(out,stderr)]
    if suite and (out/suite).is_file(): row['structured_result']=artifact(out,suite)
    return row

def run(root,out):
    root=root.resolve();out=out.resolve()
    if out.is_relative_to(root) or root.is_relative_to(out):
        raise ValueError('Evidence output must be disjoint from checkout')
    before=tracked(root)
    fixture=artifact(root,FIXTURE)
    if fixture['sha256']!=FIXTURE_SHA: raise ValueError('Frozen fixture hash mismatch')
    policy=load(root/POLICY);inventory=load(root/REGISTRY)
    criteria=validate_policy(policy,inventory)
    plan={'schema_version':'1.0','revision':'CQ-REV-05D','scope':'current checkout audit; all applicable pending independent review',
          'policy_sha256':fingerprint(policy),'decisions':[{'criterion_id':k,'criterion_version':v['version'],
          'applicability':'APPLICABLE','reason':'Conservative current audit; no exemption approved','approval_ref':None} for k,v in criteria.items()]}
    out.mkdir(parents=True,exist_ok=False)
    env_record=environment()
    env=dict(env_record['env'])
    env['PYTHONPATH']=str(root/'code_quality')
    env_record['actual_child_env']=env
    py=sys.executable
    # Fixed trusted command set. Exact case IDs are recorded, not inferred from counts.
    specs=[
      ('inspector_tests', [py,'-B','-c',_CHILD,json.dumps(['discover',['code_quality/tests']]),str(out/'inspector_tests.json')], 'inspector_tests.json', 161),
      ('product_tests',[py,'-B','-c',_CHILD,json.dumps(['discover',['tests']]),str(out/'product_tests.json')],'product_tests.json',193),
      ('reader_tests',[py,'-B','-c',_CHILD,json.dumps(['modules',READER]),str(out/'reader_tests.json')],'reader_tests.json',23),
      ('inventory',[py,'-B','code_quality/inspector_audit.py','.', '--output',str(out/'audit.json')],None,None),
      ('policy',[py,'-B','code_quality/quality_specification.py','.'],None,None),
      ('meta',[py,'-B','code_quality/meta_verification.py','.','--output',str(out/'meta.json'),'--require-match'],None,None),
      ('mutation',[py,'-B','code_quality/inspector_mutation.py','.','--output',str(out/'mutations')],None,None)]
    inspector_prefix=('code_quality/','knowledgeGraph/quality/','.github/workflows/')
    manifests={
      'target_sha256': [r for r in before if not r['path'].startswith(inspector_prefix)],
      'inspector_sha256': [r for r in before if r['path'].startswith(inspector_prefix)],
      'environment_sha256':env_record,
      'case_sha256':[{'id':n,'args':args,'suite':suite,'expected_count':count} for n,args,suite,count in specs],
      'fixture_sha256':[fixture]}
    bindings={k:write(out,k+'.json',v) for k,v in manifests.items()}
    context={k:artifact(out,p)['sha256'] for k,p in bindings.items()}
    context.update(policy_sha256=fingerprint(policy),plan_sha256=fingerprint(plan))
    rows=[run_check(root,out,n,args,env,suite,count) for n,args,suite,count in specs]
    unchanged=before==tracked(root) and fixture==artifact(root,FIXTURE)
    report={'run_id':str(uuid.uuid4()),'tracked_inputs_unchanged':unchanged,'checks':rows,
            'status':'PASS' if unchanged and all(r['status']=='PASS' for r in rows) else 'FAIL'}
    write(out,'controller.json',report)
    records=[]
    audit=load(out/'audit.json') if (out/'audit.json').is_file() else {}
    inventory_run=next(x for x in rows if x['id']=='inventory')
    for k,c in criteria.items():
        status='NOT_EVALUATED';reason='No criterion-level assessment established by these scoped executions';refs=[]
        if k in ('QA-02-001','QA-08-001') and unchanged and inventory_run['status']=='PASS':
            value=audit.get('architecture',{}).get('status') if k=='QA-02-001' else audit.get('inventory_status')
            if value=='PASS':
                status='PASS';reason='Scoped static check only; independent approval pending'
                refs=[{'path':'audit.json','sha256':artifact(out,'audit.json')['sha256'],
                       'kind':'architecture_report' if k=='QA-02-001' else 'inventory_report'}]
        records.append({'criterion_id':k,'criterion_version':c['version'],'run_id':report['run_id'],
                        'context':dict(context),'status':status,'reason':reason,'evidence':refs})
    bundle={'policy':policy,'inventory':inventory,'plan':plan,'context':context,'records':records,
            'bindings':bindings,'reviews':[]}
    validate_results(records,policy,inventory,plan,context,out,bindings)
    write(out,'bundle.json',bundle)
    gate=evaluate(policy,inventory,plan,context,records,bindings,out,[],None,'G5')
    write(out,'gate.json',gate)
    summary={'controller_status':report['status'],'tracked_inputs_unchanged':unchanged,
             'checks':[{'id':r['id'],'status':r['status'],'tests':r.get('counts',{}).get('tests')} for r in rows],
             'criteria':len(records),'recorded_pass':sum(r['status']=='PASS' for r in records),
             'gate_status':gate['status'],'stages':[{ 'gate':s['gate'],'status':s['status'],
                 'blocking':sum(r['blocking'] for r in s['criteria'])} for s in gate['stages']]}
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    r=run(a.root,a.output)
    print(json.dumps(r,sort_keys=True))
    return int(r['controller_status']!='PASS')

if __name__=='__main__':
    raise SystemExit(main())
