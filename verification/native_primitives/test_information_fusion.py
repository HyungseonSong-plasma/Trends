"""Independent authored fusion controls; no real reference inputs."""
import unittest
from dataclasses import replace
from types import SimpleNamespace as NS
from verification.native_primitives.spatial_graph import Node,Edge
from verification.native_primitives.structure_hypotheses import compose
from verification.native_primitives.information_fusion import fuse,verify,components


def fixture():
    a,b,c,d=((0,0,0,i) for i in range(4))
    nodes=(Node("r:0","SYMBOL_RUN",(a,),(10,10,20,20),20,10),
           Node("r:1","SYMBOL_RUN",(b,),(21,5,25,10),10,5),
           Node("r:2","SYMBOL_RUN",(c,),(10,30,20,40),40,10),
           Node("r:3","SYMBOL_RUN",(d,),(21,15,25,20),20,5),
           Node("s:0:0","HORIZONTAL_STROKE",((0,0),),(10,25,25,25),width=1))
    edges=(Edge("SUPERSCRIPT_HYPOTHESIS","r:0","r:1",()),
           Edge("SUPERSCRIPT_HYPOTHESIS","r:0","r:3",()),
           Edge("ABOVE_STROKE","r:0","s:0:0",()),
           Edge("BELOW_STROKE","r:2","s:0:0",()),
           Edge("RIGHT_NEAR","r:0","r:3",()))
    # compose hashes a dataclass, so use the production graph record.
    from verification.native_primitives.spatial_graph import Graph
    graph=Graph("R1C-01","inv","detail","drawings",(100,100),nodes,edges,0)
    structures=compose(graph)
    labels=NS(labels=(),attachments=())
    inv=NS(glyphs=tuple(NS(ref=x) for x in (a,b,c,d)))
    page=NS(width=100,height=100)
    keys=(((a,d),(10,10,25,20)),((a,c),(10,10,20,40)))
    return page,inv,graph,structures,labels,None,keys,{0}


class FusionTests(unittest.TestCase):
    def test_typed_fraction_and_legacy_projection(self):
        args=fixture()
        out=fuse(*args)
        self.assertTrue(verify(out,*args[1:5]))
        fraction=next(h for h in args[3].hypotheses if h.kind=="FRACTION")
        vector=next(c for c in out if fraction.id in c.structures and "COMPOSITE" in c.channels)
        self.assertEqual(vector.stroke_refs,((0,0),))
        legacy=next(c for c in out if "d3:1" in c.origins)
        self.assertIn(fraction.id,legacy.crossing_structures)
        self.assertNotIn(fraction.id,legacy.structures)

    def test_dedup_and_ambiguity(self):
        args=fixture()
        out=fuse(*args)
        c=next(c for c in out if "d3:0" in c.origins)
        self.assertTrue({"D3","D4","RIGHT_COMPONENT","COMPOSITE"}<=set(c.channels))
        self.assertEqual(c.status,"AMBIGUOUS")
        self.assertGreater(c.group_size,1)
        self.assertEqual(out,fuse(*args))

    def test_components_preserve_isolated_nodes(self):
        _,_,graph,*_=fixture()
        groups=components(graph,{"RIGHT_NEAR"})
        self.assertIn(("r:1",),groups)
        self.assertIn(("r:0","r:3"),groups)
        self.assertEqual(len(components(graph,None)),1)

    def test_tamper_rejected(self):
        args=fixture()
        out=fuse(*args)
        with self.assertRaises(ValueError):
            verify((replace(out[0],glyph_refs=((9,9,9,9),)),*out[1:]),*args[1:5])

    def test_empty(self):
        page,inv,graph,structures,labels,*_=fixture()
        graph=replace(graph,nodes=(),edges=())
        inv=NS(glyphs=())
        structures=compose(graph)
        out=fuse(page,inv,graph,structures,labels,None,(),set())
        self.assertEqual(out,())
        self.assertTrue(verify(out,inv,graph,structures,labels))
