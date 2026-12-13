"""Authored, reference-independent local assembly controls."""
import unittest
from dataclasses import replace
from types import SimpleNamespace as NS
from verification.native_primitives.spatial_graph import Node,Edge,Graph
from verification.native_primitives.structure_hypotheses import compose
from verification.native_primitives.bounded_assembly import assemble,verify


def fixture():
    refs=[(0,i,0,0) for i in range(8)]
    def node(i,box,line,size=10):
        return Node("r:"+str(i),"SYMBOL_RUN",(refs[i],),box,box[3],size,(0,line,0))
    nodes=(node(0,(10,10,15,20),0),node(1,(16,10,22,20),0),
           node(2,(10,32,15,42),1),node(3,(16,32,22,42),1),
           node(4,(23,4,27,9),2,5),node(5,(40,10,50,20),0),
           node(6,(10,47,20,57),3),node(7,(70,47,80,57),3),
           Node("s:0:0","HORIZONTAL_STROKE",((0,0),),(10,26,22,26),width=1))
    def edge(k,a,b):
        return Edge(k,a,b,())
    edges=(edge("RIGHT_NEAR","r:0","r:1"),edge("RIGHT_NEAR","r:2","r:3"),
           edge("SUPERSCRIPT_HYPOTHESIS","r:1","r:4"),
           edge("ABOVE_STROKE","r:0","s:0:0"),edge("ABOVE_STROKE","r:1","s:0:0"),
           edge("BELOW_STROKE","r:2","s:0:0"),edge("BELOW_STROKE","r:3","s:0:0"))
    graph=Graph("R1C-01","inv","detail","drawings",(100,100),nodes,edges,0)
    structures=compose(graph)
    labels=NS(labels=(NS(id="l:0",node_ids=("r:5",)),),
              attachments=(NS(label_id="l:0",anchor_node_ids=("r:1",)),))
    inv=NS(glyphs=tuple(NS(ref=r,char=t) for r,t in zip(refs,("a","+","b","c","2","(1)","x","y"))))
    page=NS(width=100,height=100,gutter=(55,65))
    return page,inv,graph,structures,labels


class AssemblyTests(unittest.TestCase):
    def test_multi_run_fraction(self):
        args=fixture()
        out=assemble(*args)
        f=[c for c in out if "FRACTION" in c.channels]
        self.assertEqual(len(f),1)
        self.assertEqual(f[0].node_ids,("r:0","r:1","r:2","r:3","s:0:0"))
        self.assertEqual(f[0].stroke_refs,((0,0),))
        self.assertEqual(f[0].bbox,(10,10,22,42))
        self.assertTrue(verify(out,args[1],args[2]))

    def test_script_and_label_expand_base_row(self):
        out=assemble(*fixture())
        self.assertTrue(any("SCRIPT" in r.channels and r.node_ids==("r:0","r:1","r:4") for r in out))
        self.assertTrue(any("LABEL" in r.channels and r.node_ids==("r:0","r:1","r:5") for r in out))

    def test_multiline_and_column(self):
        out=assemble(*fixture())
        self.assertTrue(any("MULTILINE" in r.channels and {"r:2","r:3","r:6"}<=set(r.node_ids) for r in out))
        self.assertFalse(any("MULTILINE" in r.channels and "r:7" in r.node_ids and "r:6" in r.node_ids for r in out))

    def test_prose_not_automatically_absorbed(self):
        page,inv,graph,structures,labels=fixture()
        inv=NS(glyphs=tuple(NS(ref=g.ref,char="prose" if i==5 else g.char) for i,g in enumerate(inv.glyphs)))
        labels=NS(labels=(),attachments=())
        out=assemble(page,inv,graph,structures,labels)
        self.assertFalse(any("r:5" in c.node_ids for c in out))
        self.assertTrue(any(c.node_ids==("r:0","r:1") for c in out))

    def test_exact_dedup_replay_and_tamper(self):
        args=fixture()
        out=assemble(*args)
        self.assertEqual(out,assemble(*args))
        self.assertEqual(len(out),len({(r.glyph_refs,r.stroke_refs,r.bbox) for r in out}))
        with self.assertRaises(ValueError):
            verify((replace(out[0],bbox=(1,1,2,2)),*out[1:]),args[1],args[2])

    def test_empty(self):
        page,inv,graph,structures,labels=fixture()
        graph=replace(graph,nodes=(),edges=())
        inv=NS(glyphs=())
        labels=NS(labels=(),attachments=())
        self.assertEqual(assemble(page,inv,graph,compose(graph),labels),())
