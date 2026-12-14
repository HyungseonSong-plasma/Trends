import unittest
from evaluate import *
def l(x,i):return {'kind':'ID','value':x,'children':[],'refs':[i]}
def op(k,*c):return {'kind':k,'children':list(c),'refs':sorted(set().union(*(set(x['refs']) for x in c)))}
class T(unittest.TestCase):
 def test_exact(self):self.assertEqual(canonical(op('FRAC',l('x',1),l('y',2))),['FRAC',['ID','x'],['ID','y']])
 def test_swap(self):
  a=canonical(op('FRAC',l('x',1),l('y',2)));b=canonical(op('FRAC',l('y',2),l('x',1)));self.assertNotEqual(a,b);self.assertEqual(len(facts(a)[1]&facts(b)[1]),0)
 def test_group(self):self.assertNotEqual(facts(['ADD',['ADD',['ID','x'],['ID','y']],['ID','z']])[0],facts(['ADD',['ID','x'],['ID','y'],['ID','z']])[0])
 def test_nested(self):self.assertEqual(len(facts(['ROOT',['FRAC',['ID','x'],['ID','y']]])[1]),3)
 def test_duplicate(self):
  with self.assertRaises(ValueError):canonical(op('FRAC',l('x',1),l('y',1)))
 def test_bad_arity(self):
  with self.assertRaises(ValueError):canonical(op('FRAC',l('x',1)))
 def test_missing_ref(self):
  a=op('ROOT',l('x',1));a['refs']=[2]
  with self.assertRaises(ValueError):canonical(a)
 def test_unsupported(self):
  r=evaluate_row({'id':'x','ast':['ID','x']},{'status':'ABSTAIN_UNSUPPORTED_PARENT','semantic_admission':'NOT_EVALUATED','selected_alternative':None,'alternatives':[],'role_hypotheses':{}},{'nodes':[]},{'alternatives':[]});self.assertEqual(r['best_node'],0);self.assertEqual(score([r])['known_unsupported'],1)
 def test_no_imputation(self):
  r=evaluate_row({'id':'x','ast':['ID','x']},{'status':'ROLE_AST_REVIEW','semantic_admission':'NOT_EVALUATED','selected_alternative':None,'alternatives':[{'parent_alternative':0,'status':'UNRESOLVED','ast':None,'reason':'test'}],'role_hypotheses':{}},{'nodes':[{'ordinal':1}]},{'alternatives':[{}]});self.assertEqual(score([r])['known_no_complete_reviewed'],1)
 def test_unresolved_alternative(self):
  a={'parent_alternative':0,'status':'COMPLETE_RESTRICTED_GRAMMAR_HYPOTHESIS','ast':l('x',1)};b={'parent_alternative':1,'status':'UNRESOLVED','ast':None,'reason':'test'};r=evaluate_row({'id':'x','ast':['ID','x']},{'status':'ROLE_AST_REVIEW','semantic_admission':'NOT_EVALUATED','selected_alternative':None,'alternatives':[a,b],'role_hypotheses':{}},{'nodes':[{'ordinal':1}]},{'alternatives':[{},{}]});self.assertTrue(r['any_exact']);self.assertFalse(r['all_alternatives_exact'])
if __name__=='__main__':unittest.main()
