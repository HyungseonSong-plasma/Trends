"""Read-only audit of current product counterexamples. No product acceptance."""
import argparse
import ast
from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import patch
import subprocess

from document.evidence import Evidence, canonical, digest, verify_page
from document.equations import extract_equations
from document.scientific_objects import extract_scientific_objects
from document.validation import validate_structure
from test_scientific_objects import mixed_fixture
from test_equations import fixture as equation_fixture
from test_tables import fixture as table_fixture
from improvements import inspect_roadmap
from versioning import artifact
from conformance import load

PLAN='knowledgeGraph/quality/cq_rev05e/audit_plan.json'
ROADMAP='knowledgeGraph/development/development_roadmap_v1_22.json'

def changed_evidence(doc,pages,conf,e,record=None,manifest=None):
    m=json.loads(e.manifest) if manifest is None else manifest
    records=e.pages
    if record is not None:
        records=(canonical(record),*e.pages[1:])
        m['page_sha256']=[digest(x) for x in records]
    return Evidence(canonical(m),records)

def rejection(call):
    try:
        call()
    except ValueError as exc:
        return {'observation':'REJECTED','reason':str(exc),'status':'PASS_SCOPED'}
    return {'observation':'ACCEPTED','status':'FAIL_OBSERVED'}

def probe(root):
    plan=load(root/PLAN)
    results={}
    args=mixed_fixture()
    original=Evidence.verify
    full_calls=[]
    def count_full(self,*a,**kw):
        full_calls.append(1)
        return original(self,*a,**kw)
    from contextlib import ExitStack
    with ExitStack() as stack:
        stack.enter_context(patch.object(Evidence,'verify',count_full))
        calls=[stack.enter_context(patch(name,wraps=verify_page)) for name in
               ('document.evidence.verify_page','document.equations.verify_page','document.tables.verify_page','document.figures.verify_page')]
        result=extract_scientific_objects(*args)
    results['PA001']={'status':'PASS_SCOPED' if len(full_calls)==1 and sum(x.call_count for x in calls)<=len(args[1]) else 'FAIL_OBSERVED',
        'full_verifications':len(full_calls),'page_verifications':sum(x.call_count for x in calls),
        'source_pages':len(args[1]),'objects':[len(result.equations),len(result.tables),len(result.figures)]}
    doc,pages,conf,e=table_fixture()
    r=json.loads(e.pages[0])
    old=r['fragments'][0]['source']; invalid=[999,0,0]
    r['fragments'][0]['source']=invalid
    for region in r['semantic']['regions']:
        if region['grid']:
            region['grid']['rows']=[[invalid if ref==old else ref for ref in row] for row in region['grid']['rows']]
    altered=changed_evidence(doc,pages,conf,e,record=r)
    results['PA002']=rejection(lambda:altered.verify(doc,pages,conf))
    results['PA002']['invalid_reference']=invalid
    results['PA002']['record_and_manifest_rehashed']=True
    doc,pages,conf,e=equation_fixture([((10,20,90,30),'a=b (1)')])
    m=json.loads(e.manifest)
    node=m['nodes'][0]; node['parent']='nonexistent-parent'
    altered=changed_evidence(doc,pages,conf,e,manifest=m)
    results['PA003']=rejection(lambda:altered.verify(doc,pages,conf))
    results['PA003']['altered_node']=node['id']
    results['PA003']['projection_unchanged']=True
    issues=validate_structure(doc,(pages[0],pages[0]))
    results['PA004']={'status':'PASS_SCOPED' if any(i.severity=='ERROR' for i in issues) else 'FAIL_OBSERVED',
        'duplicate_page_number':pages[0].number,'issues':[{'code':i.code,'severity':i.severity} for i in issues]}
    numbered=extract_equations(*equation_fixture([((10,20,90,30),'a=b (1)')]))
    unnumbered=extract_equations(*equation_fixture([((10,20,90,30),'a=b')]))
    results['PA005']={'status':'LIMITATION_OBSERVED','numbered':len(numbered),'unnumbered':len(unnumbered),
                      'semantic_accuracy':'NOT_EVALUATED'}
    trees={n:ast.parse((root/'document'/n).read_text()) for n in ('equations.py','tables.py','figures.py')}
    signatures={n:ast.dump(next(x for x in t.body if isinstance(x,ast.FunctionDef) and x.name=='_valid'),include_attributes=False) for n,t in trees.items()}
    results['PA006']={'status':'STATIC_FINDING','identical_valid_functions':len(set(signatures.values()))==1,
        'native_traversal_functions':{n:[x.name for x in t.body if isinstance(x,ast.FunctionDef) and x.name in ('_native','_glyphs')] for n,t in trees.items()}}
    paths=('cli.py','storage/structure_repository.py','storage/structure_schema.py')
    results['PA007']={'status':'STATIC_FINDING','aggregate_symbol_mentions':{p:'extract_scientific_objects' in (root/p).read_text() for p in paths},
                      'aggregate_contract_mentions':{p:'ScientificObjectSources' in (root/p).read_text() for p in paths}}
    roadmap=inspect_roadmap(load(root/ROADMAP),root)
    baseline=plan['product_baseline']
    diff=subprocess.run(['git','diff','--name-only',baseline,'HEAD','--','cli.py','collection','core','document','reader','storage','tests','pyproject.toml'],cwd=root,check=True,capture_output=True,text=True).stdout.splitlines()
    return {'schema_version':'1.0','scope':plan['revision'],'plan':artifact(root,PLAN),'product_baseline':baseline,
        'product_differences':diff,'cases':[{**case,**results[case['id']]} for case in plan['cases']],
        'roadmap':{k:roadmap[k] for k in ('status','issues','counts','unbound_historical_closures','closure_adequacy')},
        'quality_gate':'NOT_EVALUATED','scientific_accuracy':'NOT_EVALUATED'}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    result=probe(a.root.resolve())
    with a.output.open('x') as f:json.dump(result,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(result,sort_keys=True))
    return int(bool(result['product_differences']))

if __name__=='__main__':
    raise SystemExit(main())
