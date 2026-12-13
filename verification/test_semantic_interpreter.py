import unittest
from dataclasses import replace
from math_engine.semantic_interpreter import interpret,interpret_synthetic,expression_tree
from math_engine.semantic_registry import Vocabulary,Quantity
from math_engine.semantic import ValidationLayer,ValidationStatus
from math_engine.source import canonical
from verification.semantic_ast_fixtures import fixture,positives,negatives,seq,sym

class SemanticInterpreterTests(unittest.TestCase):
    def test_positive_fixtures(self):
        for name,tree,expected,q in positives():
            with self.subTest(name=name):
                args=fixture(name,tree,q)
                result=interpret_synthetic(**args)
                self.assertEqual(expression_tree(result),expected)
                self.assertEqual(canonical(result),canonical(interpret_synthetic(**args)))
                self.assertEqual(result.validation.findings[3].layer,ValidationLayer.AST)
                self.assertEqual(result.validation.findings[3].status,ValidationStatus.PASS)
                self.assertTrue(all(f.status==ValidationStatus.NOT_EVALUATED for f in result.validation.findings if f.layer!=ValidationLayer.AST))
    def test_negative_fixtures(self):
        for name,tree,message in negatives():
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError,message):interpret_synthetic(**fixture(name,tree))
    def test_production_disabled_and_no_claim(self):
        args=fixture("blocked",seq(sym("x")))
        with self.assertRaisesRegex(ValueError,"Production"):interpret(**args)
        for replacement in ({"claim":None},{"fixture_id":"synthetic:other"},{"forest":replace(args["forest"],selected_alternative_id=None)}):
            with self.assertRaises(ValueError):interpret_synthetic(**{**args,**replacement})
    def test_binding_and_vocabulary_guard(self):
        args=fixture("binding",seq(sym("x")))
        for replacement in ({"bindings":()},{"bindings":args["bindings"]*2},{"bindings":(replace(args["bindings"][0],observed="y"),)},{"vocabulary":Vocabulary((),())}):
            with self.assertRaises(ValueError):interpret_synthetic(**{**args,**replacement})
        with self.assertRaises(ValueError):Vocabulary((),(Quantity("q","quantity"),),(("missing","q"),))
    def test_binding_order_determinism(self):
        name,tree,_,q=positives()[0]
        args=fixture(name,tree,q)
        self.assertEqual(interpret_synthetic(**args).id,interpret_synthetic(**{**args,"bindings":tuple(reversed(args["bindings"]))}).id)
if __name__=="__main__":unittest.main()
