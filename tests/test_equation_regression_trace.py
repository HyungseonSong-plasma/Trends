import unittest
from types import SimpleNamespace as S
from verification.equation_regression_trace import conflicts,separate,fraction,line_features

def o(page,bbox,refs):
    return S(page=page,bbox=bbox,parts=[S(glyphs=[S(ref=r) for r in refs])])

class EquationRegressionTraceTests(unittest.TestCase):
    def test_conflicts_same_page(self):
        a=o(1,(0,0,10,10),[(0,0,0,0)])
        b=o(1,(9,9,11,11),[(1,0,0,0)])
        self.assertEqual(conflicts(a,b),('POSITIVE_AREA_OVERLAP',))
        self.assertEqual(conflicts(a,o(1,(20,20,30,30),[(0,0,0,0)])),('SHARED_GLYPH',))
        self.assertEqual(conflicts(a,o(2,a.bbox,[(0,0,0,0)])),())
    def test_queue_preserves_inputs(self):
        a=o(1,(0,0,10,10),[(0,0,0,0)]);b=o(1,(1,1,5,5),[(0,0,0,0)])
        c=o(1,(10,0,20,10),[(1,0,0,0)])
        queue,links=separate((a,),(b,c))
        self.assertEqual(queue,[1]);self.assertEqual(links[0],[{'legacy_index':0,'reasons':('SHARED_GLYPH','POSITIVE_AREA_OVERLAP')}])
        self.assertEqual(links[1],[])
    def test_partial_overlap_fraction(self):
        self.assertEqual(fraction((0,0,10,10),(0,0,5,10)),0.5)
        self.assertEqual(fraction((0,0,10,10),(10,0,20,10)),0)
    def test_native_features_not_scientific_label(self):
        line={'spans':[{'chars':[{'c':c} for c in 'O + e → O (1D)']} ]}
        f=line_features(line,{(0,0)},(0,0))
        self.assertEqual(f['label_suffix'],'1D')
        self.assertTrue(f['compact_math'])
        self.assertTrue(f['eligible_native_line'])
