"""Explicit reference identities and extractor-specific native behavior."""
import unittest
from types import MappingProxyType
from document.native_geometry import (valid_bbox, center_inside, contains_bbox,
                                      bounding_union, native_lines)
from document.equations import _glyphs
from document.tables import _native as table_native, _overlaps
from document.figures import _native as figure_native


def char(text='x',box=(1,2,3,4),origin=(1,3)):
    return {'c':text,'bbox':box,'origin':origin}


def detail(*chars):
    return {'blocks':[{'lines':[{'spans':[{'chars':chars}]}]}]}


class NativeGeometryTests(unittest.TestCase):
    def test_source_order_and_empty_lines(self):
        d={'blocks':[{}, {'lines':[{'spans':[{'chars':[char('α'),char(' ')]},
                         {'chars':[char('β')]}]}, {'spans':[]}]},
                     {'lines':[{'spans':[{'chars':[char('γ')]}]}]}]}
        rows=[(line,[(ref,c['c']) for ref,c,_ in glyphs]) for line,glyphs in native_lines(d)]
        self.assertEqual(rows,[((1,0),[((1,0,0,0),'α'),((1,0,0,1),' '),((1,0,1,0),'β')]),
                               ((1,1),[]),((2,0),[((2,0,0,0),'γ')])])
    def test_bbox_validity(self):
        self.assertTrue(valid_bbox((-2,0,1,3)))
        for box in ((0,0,0,1),(2,0,1,1),(0,0,1,0),(0,0,1),
                    (0,0,1,1,2),(0,0,float('inf'),1),(0,0,1,float('nan'))):
            with self.subTest(box=box):self.assertFalse(valid_bbox(box))
    def test_boundary_semantics(self):
        outer=(0,0,10,10)
        self.assertTrue(center_inside(outer,(9,1,11,3)))
        self.assertFalse(contains_bbox(outer,(9,1,11,3)))
        self.assertTrue(contains_bbox(outer,outer))
        self.assertFalse(contains_bbox(outer,(1,1,1,2)))
        self.assertFalse(center_inside(outer,(10,1,12,3)))
        self.assertTrue(_overlaps(outer,(9,1,11,3)))
        self.assertFalse(_overlaps(outer,(10,1,11,3)))
    def test_union_exact(self):
        self.assertEqual(bounding_union([(0.25,-2,5,1),(-1,0,4,6.5)]),(-1,-2,5,6.5))
    def test_origin_policy(self):
        d=detail(char('a'),char('b',origin=(1,)),char('c',origin=(1,float('inf'))))
        self.assertEqual([g.text for g in _glyphs(d)],['a'])
        self.assertEqual([g[1] for g in table_native(d)[0][0,0]],['a','b','c'])
        self.assertEqual([g[1] for g in figure_native(d)[0][1]],['a','b','c'])
    def test_missing_origin_policy(self):
        d=detail({'c':'x','bbox':(1,2,3,4)})
        with self.assertRaises(KeyError):list(_glyphs(d))
        self.assertEqual(table_native(d)[0][0,0],[((0,0,0,0),'x',(1,2,3,4))])
        self.assertEqual(figure_native(d),[((0,0),(((0,0,0,0),'x',(1,2,3,4)),))])
    def test_invalid_refs_and_whitespace(self):
        d=detail(char(' '),char('x',(0,0,0,1)),char(3),char('z'))
        expected=[((0,0,0,0),' ',(1,2,3,4)),((0,0,0,3),'z',(1,2,3,4))]
        lines,invalid=table_native(d)
        self.assertEqual(lines[0,0],expected)
        self.assertEqual(invalid,((0,0,0,1),(0,0,0,2)))
        self.assertEqual(figure_native(d),[((0,0),tuple(expected))])
        self.assertEqual([(g.ref,g.text,g.bbox) for g in _glyphs(d)],expected)
    def test_invalid_only_and_empty_lines(self):
        d={'blocks':[{'lines':[{'spans':[]},{'spans':[{'chars':[char('x',(0,0,0,1))]}]}]}]}
        lines,invalid=table_native(d)
        self.assertEqual(dict(lines),{})
        self.assertEqual(invalid,((0,1,0,0),))
        self.assertEqual(figure_native(d),[((0,0),()),((0,1),())])
        self.assertEqual(list(_glyphs(d)),[])
    def test_readonly_native_snapshot(self):
        from test_scientific_objects import mixed_fixture
        doc,raw,conf,e=mixed_fixture()
        d=e.verify(doc,raw,conf,_snapshot=True).pages[0]['detail']
        line,glyphs=next(native_lines(d));ref,c,box=next(glyphs)
        self.assertEqual((line,ref,box),((0,0),(0,0,0,0),tuple(c['bbox'])))
        self.assertIsInstance(c,MappingProxyType)
        with self.assertRaises(TypeError):c['c']='changed'
