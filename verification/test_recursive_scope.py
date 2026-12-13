import unittest
from types import SimpleNamespace
from math_engine.recursive_scope import native_nested,scope_forest,rid
from math_engine.source import digest,canonical
def obs(t,x,y,h,w):
    return SimpleNamespace(text=t,origin=(x,y),bbox=(x,y-h*.8,x+w,y+h*.2),size=h)
def fixture():
    keys=[rid((0,0,i,0)) for i in range(5)]
    raw=dict(zip(keys,[obs("e",10,30,10,5),obs("−",15,26,7,5),obs("η",20,26,7,4),obs("2",24,23,5,3),obs("+",29,30,10,5)]))
    return keys,raw
def record(keys):
    return {"candidate_id":"fixture","bundle_id":"a"*64,"source_glyph_refs":[(0,0,i,0) for i in range(len(keys))],
        "layout_universe":keys,"projected_edges":[],"raw_mappings":[{"raw":k,"status":"ACTIVE_MUTUAL","unicode_relation":"AGREE"} for k in keys]}
class RecursiveScopeTests(unittest.TestCase):
    def test_actual_shape_nested(self):
        keys,raw=fixture()
        trees,audit=native_nested(raw,set(keys),set(keys))
        self.assertEqual(len(trees),1)
        upper=trees[0]["slots"]["upper"]
        self.assertEqual(upper[0],keys[1])
        self.assertEqual(upper[1]["slots"]["upper"],(keys[3],))
    def test_window_omission_and_disagreement(self):
        keys,raw=fixture()
        for u,a in ((set(keys)-{keys[3]},set(keys)),(set(keys),set(keys)-{keys[2]})):
            trees,audit=native_nested(raw,u,a)
            self.assertFalse(trees)
            self.assertTrue(audit)
    def test_no_selection_and_baseline_preservation(self):
        keys,raw=fixture()
        r=record(keys)
        out=scope_forest(r,raw,{"operators":[]},{"operators":[]})
        self.assertEqual(len(out["new_scope_alternatives"]),1)
        self.assertIsNone(out["forest"].selected_alternative_id)
        self.assertEqual(out["forest"].alternatives[0].alternative_id,"unresolved")
        self.assertEqual(canonical(out),canonical(scope_forest(r,raw,{"operators":[]},{"operators":[]})))
    def test_root_import_and_component_evidence(self):
        keys,raw=fixture()
        r=record(keys)
        o={"operator_ref":[0,0,0,0],"family":"ROOT","operator_kind":"SQUARE_ROOT",
           "layout":{"operator_ref":[0,0,0,0],"bounds":{},"scope":{"kind":"SEQUENCE_LAYOUT","children":[{"kind":"GLYPH","ref":[0,0,1,0]}]}}}
        comp={"operator_ref":o["operator_ref"],"family":"ROOT","prior_scope_sha256":digest(o),"operand_fragments":[],"differential_components":[]}
        out=scope_forest(r,raw,{"operators":[o]},{"operators":[comp]})
        self.assertEqual({x["route"] for x in out["new_scope_alternatives"]},{"NATIVE_NESTED_SCRIPT","PRIOR_ROOT_SCOPE_HYPOTHESIS"})
        self.assertEqual(out["operator_components"],(comp,))
        comp["operand_fragments"]=[{"glyph_refs":[[99,0,0,0]]}]
        with self.assertRaises(ValueError):scope_forest(r,raw,{"operators":[o]},{"operators":[comp]})
if __name__=="__main__":unittest.main()
