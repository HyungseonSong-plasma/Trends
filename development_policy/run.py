"""Thin, candidate-only bridge to a pinned, separate DevPolicy checkout."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def git(root, *args):
    return subprocess.run(['git',*args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--devpolicy',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--trusted',action='store_true')
    a=p.parse_args()
    dp=a.devpolicy.resolve()
    out=a.output.resolve()
    if not a.trusted:
        p.error('Explicit trusted target execution required')
    if any(x.is_relative_to(y) or y.is_relative_to(x) for x,y in ((ROOT,dp),(ROOT,out),(dp,out))):
        p.error('Target, DevPolicy and evidence paths must be disjoint')
    lock=json.loads((ROOT/'development_policy/lock.json').read_text())
    if git(dp,'rev-parse','HEAD')!=lock['commit'] or git(dp,'rev-parse','HEAD^{tree}')!=lock['tree']:
        p.error('DevPolicy pin mismatch')
    if git(dp,'status','--porcelain','--untracked-files=all'):
        p.error('DevPolicy checkout must be clean')
    sys.path.insert(0,str(dp))
    from devpolicy.profiles.trends.adapter import prepare, check_fixture, INSPECTOR_PREFIXES
    from devpolicy.controller import run_checks, write
    from devpolicy.execution import _CHILD, environment
    from devpolicy.quality_gate import evaluate, checkout_snapshot
    from devpolicy.quality_specification import fingerprint
    from devpolicy.versioning import artifact
    prepared=prepare('DEVPOLICY-REV-02','Candidate Trends main integration; product regression and static architecture only',dp)
    policy,plan,inv=(prepared[k] for k in ('policy','plan','inventory'))
    fixture=check_fixture(ROOT,prepared['profile'])
    before=checkout_snapshot(ROOT,INSPECTOR_PREFIXES+('development_policy/',))
    py=sys.executable
    env_record=environment()
    env=dict(env_record['env'])
    env['PYTHONPATH']=str(dp)
    env_record['actual_child_env']=env
    specs=[
        ('architecture',[py,'-B','-c','import json; from devpolicy.profiles.trends.adapter import check_architecture; r=check_architecture("."); print(json.dumps(r)); raise SystemExit(r["status"]!="PASS")'],None,None),
        ('product_tests',[py,'-B','-c',_CHILD,json.dumps(['discover',['tests']]),str(out/'product_tests.json')],'product_tests.json',lock['baseline']['product_tests'])
    ]
    result=run_checks(ROOT,out,specs,env,INSPECTOR_PREFIXES+('development_policy/',),trusted=True)
    if fixture!=check_fixture(ROOT,prepared['profile']) or before!=checkout_snapshot(ROOT,INSPECTOR_PREFIXES+('development_policy/',)):
        raise RuntimeError('Input changed during execution')
    if git(dp,'status','--porcelain','--untracked-files=all') or git(dp,'rev-parse','HEAD')!=lock['commit']:
        raise RuntimeError('Verifier changed during execution')
    write(out,'resolved_policy.json',policy)
    write(out,'plan.json',plan)
    prefixes=INSPECTOR_PREFIXES+('development_policy/',)
    manifests={
        'target_sha256':[r for r in before[1] if not r['path'].startswith(prefixes)],
        'inspector_sha256':{'devpolicy_commit':lock['commit'],'devpolicy_tree':lock['tree'],'target_bridge':[r for r in before[1] if r['path'].startswith(prefixes)]},
        'environment_sha256':env_record,
        'case_sha256':{'specs':specs,'actual_cases':[r.get('case_ids',[]) for r in result['checks']]},
        'fixture_sha256':[fixture]
    }
    bindings={k:write(out,k+'.json',v) for k,v in manifests.items()}
    context={k:artifact(out,v)['sha256'] for k,v in bindings.items()}
    context.update(policy_sha256=fingerprint(policy),plan_sha256=fingerprint(plan))
    # No criterion is accepted merely from command success or same-author testing.
    gate=evaluate(policy,inv,plan,context,[],bindings,out,[],None,'G5')
    write(out,'gate.json',gate)
    summary={'status':result['status'],'target_sha':before[0],'devpolicy_commit':lock['commit'],
        'policy_sha256':context['policy_sha256'],'profile':lock['profile'],'checks':[
            {'id':r['id'],'status':r['status'],'counts':r.get('counts')} for r in result['checks']],
        'gate_status':gate['status'],'independent_review':'NOT_EVALUATED',
        'adoption':'NOT_EVALUATED','excluded':lock['excluded']}
    summary['artifacts']=[artifact(out,x.relative_to(out).as_posix()) for x in sorted(out.rglob('*')) if x.is_file()]
    write(out,'summary.json',summary)
    print(json.dumps(summary,sort_keys=True))
    return int(result['status']!='PASS' or gate['status']!='BLOCKED')

if __name__=='__main__':
    raise SystemExit(main())
