"""Cumulative, fail-closed gate evaluation; a review pin is not authentication."""
import argparse
import json
import subprocess
from pathlib import Path
from quality_specification import (GATES, validate_policy, validate_plan,
    validate_results, fingerprint, need, exact, keyed, string, sha)
from conformance import load
from versioning import artifact
from quality_specification import POLICY

REGISTRY = 'knowledgeGraph/quality/cq_rev05d/inspector_inventory.json'
INSPECTOR_PREFIX = ('code_quality/', 'knowledgeGraph/quality/', '.github/workflows/')

def checkout_snapshot(root):
    head = subprocess.run(['git','rev-parse','HEAD'],cwd=root,capture_output=True,check=True,text=True).stdout.strip()
    subprocess.run(['git','diff','--quiet','HEAD','--'],cwd=root,check=True)
    p=subprocess.run(['git','ls-files','-z'],cwd=root,capture_output=True,check=True)
    names=[x.decode('utf-8') for x in p.stdout.split(b'\x00') if x]
    need(bool(names) and len(names)==len(set(names)),'Invalid tracked source inventory')
    untracked=subprocess.run(['git','ls-files','--others','--exclude-standard','-z'],cwd=root,capture_output=True,check=True)
    extra=[x.decode('utf-8') for x in untracked.stdout.split(b'\x00') if x]
    unexpected=[x for x in extra if x.endswith('.py') or x.startswith(('code_quality/','knowledgeGraph/quality/'))]
    need(not unexpected,'Untracked inspection input: '+', '.join(unexpected))
    return head,[artifact(root,n) for n in sorted(names)]

def verify_bundle_pin(root,pin):
    need(sha(pin) and artifact(root,'bundle.json')['sha256']==pin,'Bundle pin mismatch')

def verify_evidence_manifest(root,manifest):
    entries=keyed(manifest,'path')
    need('controller.json' in entries,'Missing controller execution record')
    for entry in entries.values():
        need(artifact(root,entry['path'])==entry,'Execution artifact mismatch: '+entry['path'])
    need(load(root/'controller.json')['status']=='PASS','Controller did not pass')


def evaluate(policy, inventory, plan, context, records, bindings, root,
             reviews, trusted_review_sha256, gate):
    if gate not in GATES:
        raise ValueError('Unknown gate')
    criteria=validate_policy(policy,inventory)
    decisions=validate_plan(plan,policy,inventory)
    contract=validate_results(records,policy,inventory,plan,context,root,bindings)
    by_id=keyed(records,'criterion_id')
    approved={}
    if reviews:
        need(sha(trusted_review_sha256), 'External review pin required')
        need(fingerprint(reviews)==trusted_review_sha256,'Review pin mismatch')
        for k,r in keyed(reviews,'criterion_id').items():
            exact(r,'criterion_id result_sha256 context_sha256 reviewer executor decision reason')
            need(k in by_id and r['result_sha256']==fingerprint(by_id[k]) and
                 r['context_sha256']==fingerprint(context),'Stale review binding')
            need(string(r['reviewer']) and string(r['executor']) and
                 r['reviewer'].strip().casefold()!=r['executor'].strip().casefold(),'Reviewer must differ from executor')
            need(r['decision'] in ('APPROVED','REJECTED') and string(r['reason']),'Invalid review decision')
            approved[k]=r['decision']
    elif trusted_review_sha256 is not None:
        raise ValueError('Review pin without records')
    stages=[]
    for stage in GATES[:GATES.index(gate)+1]:
        rows=[]
        for k,c in criteria.items():
            if c['gate']!=stage:
                continue
            r=by_id.get(k)
            status=r['status'] if r else 'NOT_EVALUATED'
            reasons=[]
            if r is None: reasons.append('MISSING_RESULT')
            if decisions[k]['applicability']=='APPLICABLE':
                if c['readiness']=='NOT_IMPLEMENTED': reasons.append('NOT_IMPLEMENTED')
                if c['threshold']=='UNDEFINED': reasons.append('UNDEFINED_THRESHOLD')
                if status!='PASS': reasons.append('RESULT_'+status)
            elif status!='NOT_APPLICABLE':
                reasons.append('MISSING_APPLICABILITY_RESULT')
            if approved.get(k)!='APPROVED': reasons.append('REVIEW_'+approved.get(k,'MISSING'))
            rows.append({'criterion_id':k,'required':c['required'],'status':status,
                         'review':approved.get(k,'MISSING'),'reasons':reasons,
                         'blocking':c['required'] and bool(reasons)})
        blocked=any(r['blocking'] for r in rows)
        previous_blocked=any(s['status']=='BLOCKED' for s in stages)
        stages.append({'gate':stage,'status':'BLOCKED' if blocked or previous_blocked else 'PASS',
                       'prior_gate_blocked':previous_blocked,'criteria':rows})
    return {'gate':gate,'status':stages[-1]['status'],'stages':stages,
            'contract_status':contract['contract_status'],'policy_sha256':fingerprint(policy),
            'plan_sha256':fingerprint(plan),'context_sha256':fingerprint(context),
            'review_sha256':trusted_review_sha256,'review_authenticity':'NOT_EVALUATED',
            'scope':'conditional on externally established trust; no scientific truth claim'}

def assess_bundle(root, gate, checkout, bundle_sha256, trusted_review_sha256=None):
    # Bundle is data, never executable code. Trust pins originate outside it.
    verify_bundle_pin(root,bundle_sha256)
    inputs=load(root/'bundle.json')
    exact(inputs,'policy inventory plan context records bindings reviews checkout_sha evidence_manifest')
    need(inputs['policy']==load(checkout/POLICY) and inputs['inventory']==load(checkout/REGISTRY),'Policy or inventory differs from checkout')
    head,files=checkout_snapshot(checkout)
    need(head==inputs['checkout_sha'],'Checkout identity mismatch')
    for key,expected in (('target_sha256',[r for r in files if not r['path'].startswith(INSPECTOR_PREFIX)]),('inspector_sha256',[r for r in files if r['path'].startswith(INSPECTOR_PREFIX)])):
        binding=inputs['bindings'][key]
        artifact(root,binding)
        need(load(root/binding)==expected,'Checkout snapshot differs: '+key)
    verify_evidence_manifest(root,inputs['evidence_manifest'])
    return evaluate(inputs['policy'],inputs['inventory'],inputs['plan'],inputs['context'],
                    inputs['records'],inputs['bindings'],root,inputs['reviews'],
                    trusted_review_sha256,gate)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('bundle',type=Path)
    p.add_argument('--gate',choices=GATES,default='G5')
    p.add_argument('--review-sha256')
    p.add_argument('--checkout',type=Path,required=True)
    p.add_argument('--bundle-sha256',required=True)
    a=p.parse_args()
    try:
        report=assess_bundle(a.bundle.resolve(),a.gate,a.checkout.resolve(),a.bundle_sha256,a.review_sha256)
    except (ValueError,TypeError,KeyError,OSError,AttributeError,subprocess.CalledProcessError) as exc:
        report={'gate':a.gate,'status':'ERROR','reason':str(exc)}
    print(json.dumps(report,sort_keys=True,allow_nan=False))
    return 0 if report['status']=='PASS' else 1

if __name__=='__main__':
    raise SystemExit(main())
