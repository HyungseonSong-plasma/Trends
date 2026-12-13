import unittest
from dataclasses import replace
from math_engine.source import *
from math_engine.spatial import *
from math_engine.layout import *
from math_engine.semantic import *

class ContractTests(unittest.TestCase):
    def setUp(self):
        s=SourceSnapshot("a"*64,1,"fixture","1","b"*64)
        self.ref=lambda k,i:SourceRef(s.id,k,str(i))
        f=self.ref("font",0)
        self.gs=tuple(self.ref("glyph",i) for i in range(5))
        self.bar=self.ref("paint",0)
        self.page=PageIR(s,CoordinateFrame(100,100,(0,0,100,100),(0,0,100,100),0,(1,0,0,1,0,0)),
            (Capability("glyph_id",EvidenceStatus.UNKNOWN,"adapter lacks exact glyph IDs"),),
            (FontEvidence(f,"fixture",None,None,None,None,("source",)),),
            tuple(GlyphEvidence(g,(i*5,10,i*5+4,20),(i*5,20),None,f,None,None,None,None,i,("source",)) for i,g in enumerate(self.gs)),
            (PaintEvidence(self.bar,(0,30,20,31),"horizontal_rule",(0,30,20,30),EvidenceStatus.OBSERVED,("source",)),))
        a,z,*_=self.gs
        rel=SpatialRelation("r","SCRIPT_HYPOTHESIS",(a,),(z,),("geometry",),EvidenceStatus.INFERRED)
        self.graph=SpatialGraph(self.page.id,(*self.gs,self.bar),(rel,),())
    def item(self,x):return LayoutItem(source=x)
    def node(self,x):return LayoutItem(node_id=x)
    def slot(self,k,*xs):return LayoutSlot(k,xs)
    def forest(self):
        a,b,c,d,e=self.gs
        n=LayoutNode("script","SCRIPT_LAYOUT",(self.slot("base",self.item(a)),self.slot("upper",self.item(b))),("r",))
        f=LayoutNode("fraction","FRACTION_LAYOUT",(self.slot("numerator",self.node("script"),self.item(c)),self.slot("rule",self.item(self.bar)),self.slot("denominator",self.item(d))))
        one=LayoutAlternative("one",(n,f),(self.node("fraction"),),(e,),("geometry",))
        two=LayoutAlternative("two",(),tuple(self.item(x) for x in (*self.gs,self.bar)),(),("flat alternative",))
        return ParseForest(self.graph.id,(*self.gs,self.bar),(one,two))
    def test_page_and_graph(self):
        self.graph.validate(self.page)
        self.assertEqual(self.page.id,digest(self.page))
        self.assertNotEqual(self.page.snapshot.id,replace(self.page.snapshot,adapter_version="2").id)
        self.assertEqual(len(self.page.layout_refs),6)
        self.assertIsNone(self.page.glyphs[0].unicode_observed)
    def test_bad_source_and_frame(self):
        with self.assertRaises(ValueError):
            replace(self.page,fonts=())
        with self.assertRaises(ValueError):
            replace(self.page,glyphs=self.page.glyphs*2)
        with self.assertRaises(ValueError):
            replace(self.page,snapshot=replace(self.page.snapshot,page=2))
        with self.assertRaises(ValueError):
            replace(self.page.frame,native_to_page=(0,0,0,0,0,0))
    def test_unknown_graph_endpoint_and_alternative(self):
        with self.assertRaises(ValueError):
            replace(self.graph,nodes=self.gs).validate(self.page)
        with self.assertRaises(ValueError):
            replace(self.graph,alternatives=(AlternativeGroup("a",("r","missing")),)).validate(self.page)
        with self.assertRaises(ValueError):
            replace(self.graph,relations=(replace(self.graph.relations[0],targets=(self.ref("glyph",99),)),)).validate(self.page)
    def test_recursive_forest_and_alternative_ownership(self):
        self.graph.validate(self.page)
        f=self.forest()
        f.validate(self.graph)
        self.assertIsNone(f.selected_alternative_id)
        self.assertEqual(f.id,self.forest().id)
        self.assertNotEqual(f.id,replace(f,selected_alternative_id="one").id)
    def test_missing_duplicate_and_foreign_leaf(self):
        f=self.forest()
        a=f.alternatives[0]
        for residual in ((),(self.gs[0],self.gs[4]),(self.ref("glyph",99),)):
            with self.assertRaises(ValueError):
                replace(f,alternatives=(replace(a,residual=residual),)).validate(self.graph)
    def test_cycle_shared_or_unreachable_node(self):
        f=self.forest()
        a=f.alternatives[0]
        n,z=a.nodes
        cyc=replace(n,slots=(self.slot("cycle",self.node("fraction")),))
        for nodes,roots in (((cyc,z),a.roots),(a.nodes,(self.node("fraction"),self.node("script"))),(a.nodes,(self.node("script"),))):
            with self.assertRaises(ValueError):
                replace(f,alternatives=(replace(a,nodes=nodes,roots=roots),)).validate(self.graph)
    def test_order_is_significant(self):
        f=self.forest()
        a=f.alternatives[0]
        n,z=a.nodes
        s=z.slots[0]
        changed=replace(z,slots=(replace(s,items=tuple(reversed(s.items))),*z.slots[1:]))
        after=replace(f,alternatives=(replace(a,nodes=(n,changed)),f.alternatives[1]))
        after.validate(self.graph)
        self.assertNotEqual(after.id,f.id)
    def test_semantic_selection_and_provenance(self):
        f=self.forest()
        selected=replace(f,selected_alternative_id="one")
        ast=SemanticAST(selected.id,"one","root",(SemanticNode("root","EXPRESSION",("child",),("fraction",)),SemanticNode("child","UNRESOLVED",(),("script",))))
        ast.validate(selected)
        with self.assertRaises(ValueError):
            replace(ast,forest_id=f.id).validate(f)
        with self.assertRaises(ValueError):
            replace(ast,nodes=(replace(ast.nodes[0],layout_node_ids=("bad",)),ast.nodes[1])).validate(selected)
        with self.assertRaises(ValueError):
            replace(ast,nodes=(replace(ast.nodes[0],operands=("root",)),ast.nodes[1])).validate(selected)
    def test_validation_dimensions_not_a_score(self):
        findings=tuple(ValidationFinding(k,ValidationStatus.NOT_EVALUATED,"not run",()) for k in ValidationLayer)
        ValidationReport(self.page.id,"1","fixture",findings)
        with self.assertRaises(ValueError):
            ValidationReport(self.page.id,"1","fixture",findings[:-1])
        with self.assertRaises(ValueError):
            ValidationFinding(ValidationLayer.AST,ValidationStatus.PASS,"unverified",())

if __name__=="__main__":unittest.main()
