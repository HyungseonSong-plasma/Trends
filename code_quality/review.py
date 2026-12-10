"""External repeatable code review. Trusted targets only, no OS sandbox."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from architecture import check_architecture

HOME = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(root):
    return {str(p.relative_to(root)): digest(p) for p in root.rglob('*') if p.is_file()}


def without_timing(value):
    if isinstance(value, dict):
        return {k: without_timing(v) for k,v in value.items() if k != 'elapsed_ms'}
    if isinstance(value, list):
        return [without_timing(v) for v in value]
    return value


def compare_layout(actual, expected):
    # All page records, not just aggregate counts. Preserve order and warnings.
    return without_timing(actual) == without_timing(expected)


def test_count(text):
    match = re.search(r'^Ran (\d+) tests? in ', text, re.M)
    return int(match[1]) if match else 0


def run(root, output, name, args, timeout=180):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(root))
    try:
        p = subprocess.run([sys.executable, *args], cwd=root, env=env,
                           capture_output=True, text=True, timeout=timeout)
        (output/f'{name}.stdout.log').write_text(p.stdout, encoding='utf-8')
        (output/f'{name}.stderr.log').write_text(p.stderr, encoding='utf-8')
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        (output/f'{name}.error.log').write_text(str(exc))
        return None, '', str(exc)


def static_layout(root):
    path = root/'research_app/document/layout.py'
    tree = ast.parse(path.read_text())
    functions = []
    for fn in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        numbers = [{'line': n.lineno, 'value': n.value} for n in ast.walk(fn)
                   if isinstance(n, ast.Constant) and type(n.value) is float and 0 < n.value < 1]
        loops = [n.lineno for n in ast.walk(fn) if isinstance(n, (ast.For, ast.While, ast.comprehension)) and hasattr(n, 'lineno')]
        comprehensions = [n.lineno for n in ast.walk(fn) if isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))]
        functions.append({'function': fn.name,'line':fn.lineno,'lines':fn.end_lineno-fn.lineno+1,
                          'fractional_literals':numbers,'loop_lines':loops,'comprehension_lines':comprehensions})
    readme = (root/'README.md').read_text() if (root/'README.md').is_file() else ''
    stale = [line for line in readme.splitlines() if ('python -m quality.' in line or 'pip install' in line and 'requirements-dev.txt' in line)
             and not (root/'quality').is_dir()]
    return functions, stale


def review(target, output, papers):
    target, output = target.resolve(), output.resolve()
    if not target.is_dir() or not (target/'research_app/document/layout.py').is_file():
        raise ValueError('Expected a Research App root containing layout.py')
    if output.is_relative_to(target) or output.is_relative_to(HOME/'baseline') or target.is_relative_to(output):
        raise ValueError('Output must be separate from target and baseline')
    output.mkdir(parents=True, exist_ok=False)
    original = snapshot(target)
    manifest = json.loads((HOME/'baseline/manifest.json').read_text())
    checks, findings = [], []
    def add(name, status, evidence):
        checks.append({'check':name,'status':status,'evidence':evidence})
    with tempfile.TemporaryDirectory(prefix='layout-review-') as tmp:
        root = Path(tmp)/'target'
        shutil.copytree(target, root, ignore=shutil.ignore_patterns('__pycache__','.git','.venv','.coverage*'))
        syntax_errors = []
        sources = list((root/'research_app').rglob('*.py'))+list((root/'tests').rglob('*.py'))+list((root/'verification').rglob('*.py'))
        for path in sources:
            try: ast.parse(path.read_text(), filename=str(path))
            except (SyntaxError, UnicodeError) as exc: syntax_errors.append(str(exc))
        add('syntax','FAIL' if syntax_errors else 'PASS',{'files':len(sources),'errors':syntax_errors})
        errors = check_architecture(root)
        add('architecture','FAIL' if errors else 'PASS',errors)
        changed = [n for n,h in manifest['protected_product'].items() if not (root/n).is_file() or digest(root/n)!=h]
        add('protected_rev02_08_sources','FAIL' if changed else 'PASS',{'count':len(manifest['protected_product']),'changed':changed})
        functions, stale = static_layout(root)
        findings.append({'id':'CQ-07','status':'REVIEW','evidence':functions,'reason':'static candidates only; human judgement required for literals, duplication and responsibility'})
        findings.append({'id':'CQ-09','status':'FINDING' if stale else 'CLEAR','evidence':stale})
        # Use coverage if available in the same interpreter; never install anything.
        import importlib.util
        coverage = importlib.util.find_spec('coverage') is not None
        prefix = ['-m','coverage','run','--branch','--source=research_app.document.layout'] if coverage else []
        args = ['-m','unittest','discover','-s','tests','-v']
        if coverage: args = prefix+args
        rc, out, err = run(root,output,'product_tests',args)
        count = test_count(out+err)
        add('product_tests','BLOCKED' if rc is None else 'PASS' if rc==0 and count>=47 else 'FAIL',{'count':count,'returncode':rc,'minimum_expected':47})
        if coverage and rc==0:
            rc2, _, _ = run(root,output,'coverage',['-m','coverage','json','-o',str(output/'coverage.json')])
            c = json.loads((output/'coverage.json').read_text())['totals'] if rc2==0 else None
            add('layout_coverage','MEASURED' if c else 'BLOCKED',c)
        else: add('layout_coverage','BLOCKED','coverage unavailable or product test failure')
        rc,out,err=run(root,output,'candidate_tests',['-m','unittest','-v', *['verification.'+p.stem for p in sorted((root/'verification').glob('test_*.py'))]])
        count=test_count(out+err)
        add('candidate_tests','BLOCKED' if rc is None else 'PASS' if rc==0 and count>=23 else 'FAIL',{'count':count,'returncode':rc,'minimum_expected':23})
        rc,out,err=run(root,output,'layout_behavior',[str(HOME/'profiles/layout_probe.py')])
        if rc==0:
            probes=json.loads(out); findings.extend(probes)
            expected_ids={f'CQ-0{i}' for i in range(1,7)}
            add('behavior_probes','PASS' if {p['id'] for p in probes}==expected_ids and len(probes)==6 else 'FAIL',{'count':len(probes),'meaning':'execution only, not defect-free'})
        else: add('behavior_probes','BLOCKED' if rc is None else 'FAIL',{'returncode':rc})
        findings.append({'id':'CQ-08','status':'REVIEW','evidence':'external probes cover CQ-01..06; product test completeness and semantic oracle still require review'})
        fingerprints={p.name:digest(p) for p in papers if p.is_file()}
        frozen=HOME/'baseline/layout_rev03_01.json'
        if len(papers)!=3 or fingerprints!=manifest['papers']:
            add('layout_regression','BLOCKED','missing or mismatched fixture fingerprint')
        elif digest(frozen)!=manifest['layout_baseline_sha256']:
            add('layout_regression','FAIL','frozen baseline fingerprint mismatch')
        else:
            paths={p.name:p.resolve() for p in papers}
            order=[r['paper'] for r in json.loads(frozen.read_text())['readers']['legacy']]
            rc,out,err=run(root,output,'layout_regression',['-m','verification.layout_probe','--trusted-fixtures',*[str(paths[n]) for n in order]])
            if rc==0:
                actual=json.loads(out); expected=json.loads(frozen.read_text()); equal=compare_layout(actual,expected)
                add('layout_regression','PASS' if equal else 'FAIL',{'runs':sum(map(len,actual['readers'].values())), 'pages':sum(r['pages'] for rows in actual['readers'].values() for r in rows), 'exact_except_elapsed_ms':equal})
            else: add('layout_regression','BLOCKED' if rc is None else 'FAIL',{'returncode':rc})
    add('original_target_integrity','PASS' if snapshot(target)==original else 'FAIL',{'files':len(original)})
    statuses={c['status'] for c in checks}
    report={'tool_version':'0.1.0','target':str(target),'checks':checks,'findings':sorted(findings,key=lambda r:r['id']),
            'execution_status':'FAIL' if 'FAIL' in statuses else 'BLOCKED' if 'BLOCKED' in statuses else 'PASS',
            'review_status':'NEEDS_REVIEW' if any(r['status'] in {'FINDING','REVIEW'} for r in findings) else 'NO_FINDINGS_IN_SCOPE',
            'full_quality_gate':'NOT_EVALUATED','limitations':['trusted execution only; temporary copy is not a security sandbox','Ruff/mypy/security/license and semantic fidelity not evaluated','layout regression only; no new DB/render regression','static hints and empirical performance are not proofs']}
    (output/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--papers',type=Path,nargs='*',default=[])
    parser.add_argument('--trusted-target',action='store_true',required=True)
    args=parser.parse_args()
    result=review(args.target,args.output,args.papers)
    print(json.dumps({k:result[k] for k in ('execution_status','review_status','full_quality_gate')},indent=2))
    raise SystemExit(1 if result['execution_status']=='FAIL' or result['review_status']=='NEEDS_REVIEW' and result['execution_status']=='PASS' else 2 if result['execution_status']=='BLOCKED' else 0)
