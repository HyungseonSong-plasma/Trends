import unittest
from math_engine.recursive_layout import parse,chain
from math_engine.source import canonical
def raw(i):return f"R:0:0:0:{i}"
def fixture(n,edges,bar=False):
    refs=[(0,0,0,i) for i in range(n)]
    u=[raw(i) for i in range(n)]+(["P:0"] if bar else [])
    def key(x):return raw(x) if isinstance(x,int) else x
    return {"candidate_id":"fixture","bundle_id":"a"*64,"source_glyph_refs":refs,"layout_universe":u,
        "projected_edges":[{"kind":k,"source":key(a),"target":key(b)} for k,a,b in edges]}
class RecursiveLayoutTests(unittest.TestCase):
    def test_nested_script(self):
        r=fixture(4,[("UPPER",0,1),("UPPER",1,2),("LOWER",0,3)])
        out=parse(r)
        self.assertEqual(out["counts"]["scripts"],2)
        self.assertEqual(out["counts"]["nested_edges"],1)
        self.assertEqual(out["counts"]["structured_leaves"],4)
        self.assertIsNone(out["forest"].selected_alternative_id)
        self.assertEqual(canonical(out),canonical(parse(r)))
    def test_fraction_with_script(self):
        r=fixture(3,[("UPPER",0,1),("ABOVE_RULE","P:0",0),("ABOVE_RULE","P:0",1),("BELOW_RULE","P:0",2)],True)
        out=parse(r)
        self.assertEqual(out["counts"]["fractions"],1)
        self.assertEqual(out["counts"]["nested_edges"],1)
        self.assertEqual(out["counts"]["structured_leaves"],4)
    def test_chain_order(self):
        r=fixture(3,[("UPPER",0,1),("UPPER",0,2),("HORIZONTAL",2,1)])
        out=parse(r)
        node=out["forest"].alternatives[1].nodes[0]
        self.assertEqual([x.source.local_id for x in node.slots[1].items],[raw(2),raw(1)])
        self.assertIsNone(chain({1,2,3},{(1,2),(1,3)}))
    def test_competing_attachment(self):
        out=parse(fixture(3,[("UPPER",0,2),("UPPER",1,2)]))
        self.assertEqual(out["counts"]["scripts"],0)
        self.assertEqual(out["counts"]["residual_leaves"],3)
        self.assertEqual(len(out["forest"].alternatives),1)
    def test_cycle_and_unordered_side(self):
        out=parse(fixture(2,[("UPPER",0,1),("UPPER",1,0)]))
        self.assertEqual(out["counts"]["scripts"],0)
        self.assertIn("CYCLIC_SCRIPT_EVIDENCE",[d["kind"] for d in out["unresolved"]])
        out=parse(fixture(3,[("ABOVE_RULE","P:0",0),("ABOVE_RULE","P:0",1),("BELOW_RULE","P:0",2)],True))
        self.assertEqual(out["counts"]["fractions"],0)
        self.assertEqual(out["counts"]["residual_leaves"],4)
    def test_incomplete_fraction_scope(self):
        out=parse(fixture(3,[("UPPER",0,1),("ABOVE_RULE","P:0",0),("BELOW_RULE","P:0",2)],True))
        self.assertEqual(out["counts"]["fractions"],0)
        self.assertEqual(out["counts"]["scripts"],1)
    def test_nested_report_serialization(self):
        import json
        out=parse(fixture(2,[("UPPER",0,1)]))
        report={"pages":({"records":(out,)},)}
        decoded=json.loads(canonical(report))
        self.assertEqual(decoded["pages"][0]["records"][0]["forest"]["selected_alternative_id"],None)
    def test_duplicate_source(self):
        r=fixture(1,[])
        r["layout_universe"]*=2
        with self.assertRaises(ValueError):parse(r)
if __name__=="__main__":unittest.main()
