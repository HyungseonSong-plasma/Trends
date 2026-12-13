import json
import unittest
from verification.native_structure_graph import build_structure,validate_structure
from verification.native_structure_pilot import PLAN
from verification.algorithm_search.math_structure import Feature

def g(i,box,baseline,role="symbol"):
    return Feature((0,0,0,i),box,(box[0],baseline),role)

class StructureTests(unittest.TestCase):
    def setUp(self):
        self.c=json.loads(PLAN.read_text())["geometry"]

    def build(self,gs):
        m={x.ref:x for x in gs}
        q={"candidate_id":"fixture","bbox_1000":[0,0,1000,1000],"glyph_refs":list(m)}
        r=build_structure(q,m,self.c)
        validate_structure(r,q,m,self.c)
        return r,q,m

    def test_superscript_subscript_and_space(self):
        r,_,_=self.build([g(0,(10,10,20,20),20),
            g(1,(20,9,23,14),14,"digit"),g(2,(20,20,23,25),23,"digit"),
            g(3,(23,10,25,20),20,"space")])
        self.assertEqual({h["alternatives"][0]["kind"] for h in r["hypotheses"] if h["kind"]=="SCRIPT"},{"SUPERSCRIPT","SUBSCRIPT"})
        self.assertEqual(r["source_glyph_count"],4)
        self.assertEqual(len(r["space_refs"]),1)
        self.assertEqual(r["semantic_ast"],"NOT_EVALUATED")

    def test_native_bar_not_invented(self):
        a=g(0,(14,10,26,18),18)
        b=g(1,(10,20,30,21),21,"bar")
        d=g(2,(14,23,26,31),31)
        r,_,_=self.build([a,b,d])
        self.assertEqual(sum(h["kind"]=="NATIVE_BAR_FRACTION" for h in r["hypotheses"]),1)
        r,_,_=self.build([a,d])
        self.assertFalse(any(h["kind"]=="NATIVE_BAR_FRACTION" for h in r["hypotheses"]))

    def test_ambiguous_script_anchors_preserved(self):
        r,_,_=self.build([g(0,(8,10,19,20),20),g(1,(10,10,20,20),20),g(2,(20,9,23,14),14,"digit")])
        h=next(h for h in r["hypotheses"] if h["kind"]=="SCRIPT")
        self.assertEqual(h["status"],"AMBIGUOUS")
        self.assertEqual(len(h["alternatives"]),2)

    def test_delimiter_type_not_claimed(self):
        r,_,_=self.build([g(0,(0,10,2,20),20,"open"),g(1,(3,10,8,20),20),
                        g(2,(9,10,11,20),20,"close"),g(3,(12,10,14,20),20,"close")])
        self.assertEqual(r["unpaired_delimiter_refs"],[(0,0,0,3)])
        self.assertEqual(r["hypotheses"][0]["status"],"TYPE_UNVERIFIED")

    def test_exact_replay_rejects_glyph_loss(self):
        r,q,m=self.build([g(0,(10,10,20,20),20)])
        r["runs"][0]["glyph_refs"]=[]
        with self.assertRaisesRegex(ValueError,"replay mismatch"):
            validate_structure(r,q,m,self.c)
        q["glyph_refs"]=[(9,9,9,9)]
        with self.assertRaisesRegex(ValueError,"glyph roster"):
            build_structure(q,m,self.c)

if __name__=="__main__":
    unittest.main()
