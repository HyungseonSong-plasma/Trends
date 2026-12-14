import json,collections
from pathlib import Path
W=Path(__file__).resolve().parent
load=lambda p:json.loads(p.read_bytes())
def req(ok,msg):
 if not ok:raise ValueError(msg)
roles={'ROOT':['operand'],'FRAC':['numerator','denominator'],'SUB':['base','subscript'],'SUP':['base','exponent'],'EQ':['left','right'],'SUM':['lower','upper','body'],'INTEGRAL':['lower','upper','body','variable']}
def children_roles(k,n):
 if k=='ADD':
  req(n>=2,'ADD arity');return ['left','right'] if n==2 else [f'term{i}' for i in range(n)]
 req(k in roles and len(roles[k])==n,'operator arity');return roles[k]
def canonical(v):
 k=v['kind'];c=v['children'];r=v['refs'];req(type(r)==list and all(type(x)==int for x in r) and len(set(r))==len(r),'invalid refs')
 sets=[set(x['refs']) for x in c];req(sum(map(len,sets))==len(set().union(*sets)),'shared descendant glyph');req(set().union(*sets)<=set(r),'child refs missing')
 if k in ('ID','NUM'):
  req(not c and isinstance(v['value'],str) and bool(r),'leaf');return [k,v['value']]
 children_roles(k,len(c));req('value' not in v,'operator value');return [k,*(canonical(x) for x in c)]
def facts(t,path=()):
 k=t[0];leaf=k in ('ID','NUM');node=(path,k,t[1] if leaf else None);nodes={node};edges=set()
 if not leaf:
  for role,child in zip(children_roles(k,len(t)-1),t[1:],strict=True):
   cn,ce,cr=facts(child,path+(role,));nodes|=cn;edges|=ce;edges.add((node,role,cr))
 return nodes,edges,node
def evaluate_row(ref,p,sp,partial):
 req(p['semantic_admission']=='NOT_EVALUATED' and p['selected_alternative'] is None,'unexpected promotion')
 alts=p['alternatives'];ok=p['status']=='ROLE_AST_REVIEW';req(p['status'] in ('ROLE_AST_REVIEW','ABSTAIN_UNSUPPORTED_PARENT'),'status')
 req(len(alts)==len(partial['alternatives']) if ok else not alts,'parent alternative roster')
 roster={n['ordinal'] for n in sp.get('nodes',[])};trees=[];reasons=collections.Counter()
 for i,a in enumerate(alts):
  req(a['parent_alternative']==i,'parent index');req(a['status'] in ('UNRESOLVED','COMPLETE_RESTRICTED_GRAMMAR_HYPOTHESIS'),'alt status')
  if a['status']=='UNRESOLVED':req(a['ast'] is None,'unresolved AST');reasons[a['reason']]+=1;continue
  t=canonical(a['ast']);req(set(a['ast']['refs'])==roster,'full glyph coverage');trees.append(t)
 base={'reviewed':ok,'alternatives':len(alts),'complete':len(trees),'unique_complete':len({json.dumps(t) for t in trees}),'reasons':dict(reasons),'hypotheses':{k:len(v) for k,v in p['role_hypotheses'].items()}}
 if ref is None:return base
 if ref['ast'] is None:return dict(base,reference='OUTSIDE_TARGET',outside_complete=bool(trees))
 t=ref['ast'];rn,re,_=facts(t);counts=[]
 for c in trees:
  cn,ce,_=facts(c);counts.append((len(rn&cn),len(re&ce)))
 exact=sum(c==t for c in trees)
 return dict(base,id=ref['id'],reference='KNOWN',ref_nodes=len(rn),ref_edges=len(re),best_node=max((x[0] for x in counts),default=0),best_edge=max((x[1] for x in counts),default=0),exact=exact,any_exact=bool(exact),all_complete_exact=bool(trees) and exact==len(trees),all_alternatives_exact=bool(alts) and exact==len(alts),returned_wrong_only=bool(trees) and not exact,expected_kind=t[0],parent=ref.get('parent'),role=ref.get('role'),child=ref.get('child'))
def score(rows):
 known=[r for r in rows if r.get('reference')=='KNOWN'];ret=[r for r in known if r['complete']];sums=lambda rs,k:sum(r[k] for r in rs)
 return {'pages':len(rows),'reviewed':sum(r['reviewed'] for r in rows),'alternatives':sums(rows,'alternatives'),'complete':sums(rows,'complete'),'pages_complete':sum(bool(r['complete']) for r in rows),'known':len(known),'known_complete_pages':len(ret),'known_unsupported':sum(not r['reviewed'] for r in known),'known_no_complete_reviewed':sum(r['reviewed'] and not r['complete'] for r in known),'exact_any':sums(known,'any_exact'),'all_complete_exact':sums(known,'all_complete_exact'),'all_alternatives_exact':sums(known,'all_alternatives_exact'),'wrong_only_pages':sums(known,'returned_wrong_only'),'exact_alternatives':sums(known,'exact'),'complete_alternatives_known':sums(known,'complete'),'nodes':[sums(known,'best_node'),sums(known,'ref_nodes')],'edges':[sums(known,'best_edge'),sums(known,'ref_edges')],'outside':sum(r.get('reference')=='OUTSIDE_TARGET' for r in rows),'outside_complete':sum(r.get('outside_complete',False) for r in rows),'reasons':dict(sum((collections.Counter(r['reasons']) for r in rows),collections.Counter()))}
def main(i):
 refs=load(W/'reference.json'); jobs=[j for j in load(W/'jobs.json') if j['pass']==i];out={};allrows={}
 for j in jobs:
  d=W/j['dir'];res=load(W/'outputs'/f'pass{i}'/(j['key']+'.json'));rec=load(d/'receipt.json');req(res['parent_receipt_sha256']==j['receipt_sha256'] and res['pdf_sha256']==j['pdf_sha256'] and res['source_output_sha256']==rec['output_sha256'] and res['semantic_admission']=='NOT_EVALUATED' and res['main_changed_by_review'] is False,'output provenance')
  sp=load(d/'integrated/review/spatial.json')['pages'];partial=load(d/'partial.json')['pages'];rr=refs[j['cohort']] if j['cohort'] else [None]*j['pages'];rows=[]
  for n,(ref,p,s,q) in enumerate(zip(rr,res['pages'],sp,partial,strict=True),1):
   req(p['page']==s['page']==q['page']==n,'page roster');rows.append(evaluate_row(ref,p,s,q))
  out[j['key']]=score(rows);allrows[j['key']]=rows
  if j['cohort']=='R11':out[j['key']]['by_parent']={k:score([r for r in rows if r['parent']==k]) for k in sorted({r['parent'] for r in rows})};out[j['key']]['by_role']={k:score([r for r in rows if r['role']==k]) for k in sorted({r['role'] for r in rows})}
 (W/f'summary{i}.json').write_text(json.dumps(out,indent=2,sort_keys=True)+'\n');(W/f'rows{i}.json').write_text(json.dumps(allrows,indent=2,sort_keys=True)+'\n')
if __name__=='__main__':
 import sys;main(int(sys.argv[1]))
