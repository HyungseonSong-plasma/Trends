"""Bounded mutation campaign against trusted inspector source, never the product."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from conformance import load
from meta_verification import PLAN, REGISTRY, TARGETS
from quality_specification import POLICY
from versioning import artifact, digest, snapshot

MUTATION_PLAN = 'knowledgeGraph/quality/cq_rev05c/mutation_plan.json'
RUNNER = 'code_quality/meta_verification.py'

def classify(base, candidate, code, expected):
    if not isinstance(candidate, dict) or code not in (0,1):
        return 'INCONCLUSIVE', []
    if candidate['plan_sha256'] != base['plan_sha256'] or candidate['runner_sha256'] != base['runner_sha256'] or candidate['policy_sha256'] != base['policy_sha256']:
        return 'INCONCLUSIVE', []
    def identities(r):
        return [(x['id'],x['criterion'],x['adapter'],x['kind'],x['fixture'],x['expected']) for x in r['rows']]
    if identities(base) != identities(candidate) or any(r['classification'] != 'MATCH' for r in base['rows']):
        return 'INCONCLUSIVE', []
    if any(r['classification']=='ERROR' for r in candidate['rows']):
        return 'INCONCLUSIVE', []
    changed=[r['id'] for r in candidate['rows'] if r['classification']!='MATCH']
    if not changed and code==0:
        return 'SURVIVED', []
    if code==1 and changed and set(expected)<=set(changed):
        return 'KILLED', changed
    return 'INCONCLUSIVE', changed

def execute(root, output):
    result=output/'report.json'
    output.mkdir(parents=True,exist_ok=False)
    p=subprocess.run([sys.executable,'-B',str(root/RUNNER),str(root),'--output',str(result),'--require-match'],
                     cwd=root,capture_output=True,timeout=60)
    (output/'stdout.log').write_bytes(p.stdout)
    (output/'stderr.log').write_bytes(p.stderr)
    return (load(result) if result.is_file() else None),p.returncode

def campaign(root, output):
    root=root.resolve(); output=output.resolve()
    if output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError('Output must be disjoint from source')
    plan=load(root/MUTATION_PLAN)
    if plan['schema_version']!='1.0' or artifact(root,PLAN)['sha256']!=plan['fault_plan_sha256'] or artifact(root,RUNNER)['sha256']!=plan['runner_sha256']:
        raise ValueError('Frozen fault plan or runner mismatch')
    files=['code_quality/'+n for n in TARGETS]+[RUNNER,PLAN,POLICY,REGISTRY,MUTATION_PLAN]
    before=[artifact(root,p) for p in files]
    mutants=plan['mutants']
    ids=[m['id'] for m in mutants]
    if not ids or len(ids)!=len(set(ids)):
        raise ValueError('Invalid mutation IDs')
    case_ids={c['id'] for c in load(root/PLAN)['cases']}
    allowed={'code_quality/'+n for n in TARGETS}
    for m in mutants:
        if (m['path'] not in allowed or artifact(root,m['path'])['sha256']!=m['sha256'] or
                not m['expected_cases'] or not set(m['expected_cases'])<=case_ids or
                not m['before'] or m['before']==m['after'] or
                (root/m['path']).read_bytes().count(m['before'].encode())!=1):
            raise ValueError('Mutation declaration mismatch: '+m['id'])
    output.mkdir(parents=True,exist_ok=False)
    rows=[]
    with TemporaryDirectory() as tmp:
        staged=Path(tmp)/'baseline'
        for f in files:
            target=staged/f
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(root/f,target)
        frozen=snapshot(staged)
        baseline,code=execute(staged,output/'baseline')
        if (code!=0 or baseline is None or baseline['counts']['MATCH']!=len(case_ids)
                or snapshot(staged)!=frozen):
            raise ValueError('Clean baseline failed')
        for m in mutants:
            target=Path(tmp)/m['id']
            shutil.copytree(staged,target)
            if snapshot(target)!=frozen:
                raise ValueError('Copy mismatch')
            p=target/m['path']
            p.write_bytes(p.read_bytes().replace(m['before'].encode(),m['after'].encode(),1))
            mutant_snapshot=snapshot(target)
            try:
                report,rc=execute(target,output/m['id'])
                status,changed=classify(baseline,report,rc,m['expected_cases'])
                if snapshot(target)!=mutant_snapshot:
                    status='INCONCLUSIVE'
            except (OSError,ValueError,TypeError,KeyError,subprocess.TimeoutExpired) as exc:
                status,changed,rc='INCONCLUSIVE',[],None
                (output/m['id']/'error.txt').write_text(str(exc))
            rows.append({'id':m['id'],'path':m['path'],'original_sha256':m['sha256'],
                         'mutated_sha256':artifact(target,m['path'])['sha256'],
                         'target_snapshot_sha256':mutant_snapshot['sha256'],'expected_cases':m['expected_cases'],
                         'observed_mismatches':changed,'returncode':rc,'result':status})
    if before!=[artifact(root,p) for p in files]:
        raise ValueError('Original source or plan changed')
    report={'schema_version':'1.0','mutation_plan_sha256':artifact(root,MUTATION_PLAN)['sha256'],
            'fault_plan_sha256':plan['fault_plan_sha256'],'runner_sha256':plan['runner_sha256'],
            'original_inputs':before,'baseline_matches':baseline['counts']['MATCH'],
            'mutants':rows,'counts':{s:sum(r['result']==s for r in rows) for s in ('KILLED','SURVIVED','INCONCLUSIVE')},
            'scope':'preselected known defects in isolated inspector copies; not representative adequacy',
            'gate_status':'NOT_EVALUATED'}
    (output/'campaign.json').write_text(json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+'\n')
    return report

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=campaign(args.root,args.output)
    print(json.dumps(result,sort_keys=True))
    return int(result['counts']['KILLED']!=len(result['mutants']))

if __name__=='__main__':
    raise SystemExit(main())
