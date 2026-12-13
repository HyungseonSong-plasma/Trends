import unittest,json
from types import SimpleNamespace
from math_engine.layout_role_refinement import overlay_tree,refine
from math_engine.scope_conflict_audit import audit_pair,audit
from math_engine.forest_composition import compose,leaves
from math_engine.packed_forest import pack
from math_engine.source import canonical,digest
from math_engine.recursive_scope import native_lines
from verification.test_forest_composition import fixture,alt,leaf,node,script
from math_engine.layout import LayoutNode,LayoutSlot

def L(k):return ("LEAF",k)
def N(k,**slots):return ("NODE",k,tuple(sorted(slots.items())))
def g(text,x,y,h,w):return SimpleNamespace(text=text,origin=(x,y),size=h,bbox=(x,y-h*.8,x+w,y+h*.2))
def example():
    o,m,a,b,c=("R:0:0:"+str(i)+":0" for i in range(5))
    raw={o:g("√",2,25,10,8),m:g("¯",10.5,30,10,5),a:g("n",10,30,10,6),b:g("e",16,31.5,7,3),c:g("L",19,32.5,5,4)}
    outer=N("SQUARE_ROOT_LAYOUT",operator=(L(o),),scope=(N("SEQUENCE_LAYOUT",items=(L(a),L(m),L(b),L(c))),))
    child=N("SCRIPT_LAYOUT",base=(L(a),),lower=(N("SCRIPT_LAYOUT",base=(L(b),),lower=(L(c),)),))
    direct=N("SCRIPT_LAYOUT",base=(L(a),),lower=(L(c),))
    return raw,outer,child,direct,m,a,b,c
class RoleTests(unittest.TestCase):
    def test_owned_overlay_and_nested_scope(self):
        raw,outer,child,direct,m,a,b,c=example()
        row=audit_pair(outer,child,raw,set(raw),{})
        self.assertEqual(row["status"],"OVERLAID_MARK_ORDER_AMBIGUITY")
        t=overlay_tree(outer,child,row,raw,set(raw),native_lines(raw))
        self.assertIsNotNone(t)
        self.assertEqual(leaves(t),leaves(outer))
        self.assertEqual(dict(t[2])["overlay_observations"],(L(m),))
        self.assertEqual(dict(dict(t[2])["scope"][0][2])["items"],(child,))
    def test_no_skip_non_mark(self):
        raw,outer,child,direct,m,a,b,c=example()
        row=audit_pair(outer,direct,raw,set(raw),{})
        self.assertIsNone(overlay_tree(outer,direct,row,raw,set(raw),native_lines(raw)))
    def test_wrong_order_and_unverified_link(self):
        raw,outer,child,direct,m,a,b,c=example()
        row=audit_pair(outer,child,raw,set(raw),{})
        self.assertIsNone(overlay_tree(outer,child,row,raw,set(raw)-{m},native_lines(raw)))
        o=dict(outer[2])["operator"]
        wrong=N("SQUARE_ROOT_LAYOUT",operator=o,scope=(N("SEQUENCE_LAYOUT",items=(L(a),L(m),L(c),L(b))),))
        self.assertIsNone(overlay_tree(wrong,child,row,raw,set(raw),native_lines(raw)))
    def test_typed_empty_and_no_selection(self):
        orig=fixture(alt("a",[script("a",0,1)],["a"],{0,1}))
        comp=json.loads(canonical(compose(orig)))
        packed=json.loads(canonical(pack(orig,comp)))
        prior={"candidate_id":"fixture","prior_packed_sha256":digest(packed),"audit":[]}
        out=refine(orig,comp,packed,prior,{},set(),())
        self.assertFalse(out["new_hypotheses"])
        self.assertIsNone(out["selected_alternative_id"])
        self.assertEqual(out["original_alternatives"],2)
    def test_typed_prefix_and_competitor(self):
        # Use native IDs in the typed forest fixture, replacing only source IDs.
        import copy
        raw,_,_,_,m,a,b,c=example()
        inner=script("inner",1,2,"lower")
        outer=LayoutNode("outer","SCRIPT_LAYOUT",(LayoutSlot("base",(leaf(0),)),LayoutSlot("lower",(node("inner"),))))
        orig=fixture(alt("direct",[script("direct",0,2,"lower")],["direct"],{0,2}),alt("nested",[inner,outer],["outer"],{0,1,2}))
        mapping={"0":a,"1":b,"2":c,"3":"R:1:0:0:0","4":"R:1:0:0:1","5":"R:1:0:0:2"}
        def change(x):
            if isinstance(x,dict):
                return {k:mapping[v] if k=="local_id" else change(v) for k,v in x.items()}
            if isinstance(x,list):return [change(v) for v in x]
            return x
        orig=change(orig)
        from math_engine.spatial import SpatialGraph
        from math_engine.source import SourceRef
        graph=SpatialGraph(orig["graph"]["page_ir_id"],tuple(SourceRef(**x) for x in orig["graph"]["nodes"]),(),())
        orig["forest"]["graph_id"]=graph.id
        comp=json.loads(canonical(compose(orig)))
        packed=json.loads(canonical(pack(orig,comp)))
        prior={"candidate_id":"fixture","prior_packed_sha256":digest(packed),"audit":json.loads(canonical(audit(comp,raw,set(raw))))}
        out=refine(orig,comp,packed,prior,raw,set(raw))
        self.assertEqual(out["relations"][0].kind,"COMPETING_ATTACHMENT")
        self.assertFalse(out["new_hypotheses"])
if __name__=="__main__":unittest.main()
