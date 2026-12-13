import unittest,json
import pymupdf
from math_engine.observation_graph import Observation,GraphInput,build,proposals
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from verification.spatial_graph_matrix import PLAN
C=json.loads(PLAN.read_text())["rules"]
def g(i,t,x,y,h=10):
    return Observation(str(i),"TRACE",(x,y-h,x+h*.4,y),(x,y),t,h,True)
def inp(gs):
    return GraphInput("fixture",200,200,tuple(gs),())
class SpatialTests(unittest.TestCase):
    def test_locality_and_script(self):
        p=inp([g(0,"x",10,30),g(1,"2",15,25,6),g(2,"=",23,30),g(3,"y",30,30),g(4,"z",160,30)])
        out=build(p,C)
        self.assertIn(("UPPER","0","1"),out["edges"])
        self.assertFalse(any("4" in e[1:] for e in out["edges"]))
        self.assertTrue(proposals(p,out))
        self.assertEqual(out,build(p,C))
    def test_ambiguous_nearest(self):
        p=inp([g(0,"x",10,30),g(1,"a",15,30),g(2,"b",15,30)])
        self.assertEqual(set(build(p,C)["edges"]),{("HORIZONTAL","0","1"),("HORIZONTAL","0","2")})
    def test_bar_geometry(self):
        p=inp([g(0,"x",20,30),g(1,"y",20,48),Observation("bar","PATH",(15,35,40,35),active=True,rule_y=35)])
        out=build(p,C)
        self.assertIn(("ABOVE_RULE","bar","0"),out["edges"])
        self.assertIn(("BELOW_RULE","bar","1"),out["edges"])
        self.assertEqual(len(proposals(p,out)),1)
    def test_inactive_evidence_and_foreign_link(self):
        raw=Observation("r","RAW",(10,10,15,20))
        p=inp([g(0,"=",10,30),raw])
        out=build(p,C)
        self.assertIn("r",out["nodes"])
        self.assertNotIn("r",out["active_nodes"])
        with self.assertRaises(ValueError):
            GraphInput("x",100,100,(raw,),(("missing",("r",),"UNMATCHED","UNKNOWN"),)).validate()
    def test_real_api_bridge(self):
        with pymupdf.open() as doc:
            p=doc.new_page()
            p.insert_text((20,30),"x = 2")
            p.draw_line((20,45),(50,45))
            b=integrate(p,"a"*64)
            x=bridge(b,C)
            self.assertEqual(len(x.observations),len(b.trace)+len(b.raw)+len(b.paths))
            self.assertEqual(len([n for n in x.observations if n.kind=="PATH" and n.active]),1)
            self.assertTrue(proposals(x,build(x,C)))
if __name__=="__main__":unittest.main()
