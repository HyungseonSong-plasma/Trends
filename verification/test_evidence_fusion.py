import unittest
from math_engine.observation_graph import Observation,GraphInput
from math_engine.evidence_fusion import FusionIndex

class FusionTests(unittest.TestCase):
    def fixture(self):
        rs=[Observation(f"R:0:0:0:{i}","RAW",(10+i*5,10,14+i*5,20)) for i in range(5)]
        ts=[Observation(f"T:{i}","TRACE",(10+i*5,10,14+i*5,20),(10+i*5,20),"x",10,True) for i in range(4)]
        bar=Observation("P:0","PATH",(10,15,25,15),active=True,rule_y=15)
        p=GraphInput("fixture",100,100,tuple(rs+ts+[bar]),(
            ("T:0",("R:0:0:0:0",),"MUTUAL_UNIQUE","AGREE"),
            ("T:1",("R:0:0:0:1",),"MUTUAL_UNIQUE","DISAGREE"),
            ("T:2",("R:0:0:0:2","R:0:0:0:3"),"AMBIGUOUS","NOT_EVALUATED"),
            ("T:3",("R:0:0:0:4",),"MUTUAL_UNIQUE","AGREE")))
        graph={"input_id":"fixture","nodes":tuple(n.id for n in p.observations),
            "active_nodes":tuple(n.id for n in p.observations if n.active),
            "edges":(("HORIZONTAL","T:0","T:1"),("UPPER","T:1","T:3"),("ABOVE_RULE","P:0","T:0"),("BELOW_RULE","P:0","T:1"))}
        return FusionIndex(p,graph)
    def test_preserve_members_and_unicode_disagreement(self):
        x=self.fixture()
        refs=[(0,0,0,i) for i in range(4)]
        out=x.fuse("c",[50,50,400,300],refs)
        self.assertEqual(out["source_glyph_refs"],tuple(refs))
        self.assertEqual(out["counts"]["mapping_ACTIVE_MUTUAL"],2)
        self.assertEqual(out["counts"]["mapping_AMBIGUOUS"],2)
        self.assertEqual(out["counts"]["unicode_DISAGREE"],1)
        self.assertEqual(out["counts"]["path_leaves"],1)
        self.assertEqual(out["counts"]["projected_edges"],3)
        self.assertEqual(out["counts"]["boundary_edges"],1)
        self.assertEqual(len(out["layout_universe"]),5)
        self.assertEqual(out,x.fuse("c",[50,50,400,300],refs))
    def test_exclude_path_outside_box(self):
        out=self.fixture().fuse("c",[110,50,400,300],[(0,0,0,0),(0,0,0,1)])
        self.assertEqual(out["counts"]["path_leaves"],0)
        self.assertEqual(out["counts"]["projected_edges"],1)
        self.assertEqual(out["counts"]["boundary_edges"],3)
    def test_partial_path(self):
        out=self.fixture().fuse("c",[50,50,400,300],[(0,0,0,0)])
        self.assertEqual(out["counts"]["path_leaves"],0)
        self.assertEqual(out["counts"]["projected_edges"],0)
        self.assertEqual(out["counts"]["boundary_edges"],2)
    def test_duplicate_or_missing_raw(self):
        x=self.fixture()
        for refs in ([(0,0,0,0)]*2,[(0,0,0,9)]):
            with self.assertRaises(ValueError):
                x.fuse("c",[50,50,400,300],refs)
if __name__=="__main__":unittest.main()
