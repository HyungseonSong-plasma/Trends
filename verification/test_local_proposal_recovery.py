import unittest
from verification.local_proposal_recovery import half_column,glyph_suffix,assess,token
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import Feature

def line(i,x,y,n=6):
    gs=tuple(Feature((0,i,0,j),(x+j*2,y,x+j*2+1,y+3),(x+j*2,y+3),"relation" if j==2 else "symbol") for j in range(n))
    return Line((0,i),(x,y,x+(n-1)*2+1,y+3),frozenset(g.ref for g in gs),None,False,0,True,True,False,gs)

class RecoveryTests(unittest.TestCase):
    def test_columns_do_not_mix(self):
        p=SourcePage("fixture",1,100,100,None,tuple(line(i,x,y) for i,(x,y) in enumerate(((10,10),(10,20),(60,10),(60,20)))),(),())
        pool=half_column(p)
        self.assertTrue(pool.items)
        self.assertTrue(all(k[1][2]<=50 or k[1][0]>=50 for k in pool.items))

    def test_suffix_is_native_subset(self):
        p=SourcePage("fixture",1,100,100,None,(line(0,10,10),),(),())
        pool=glyph_suffix(p)
        self.assertEqual(sorted(len(k[0]) for k in pool.items),[4,5,6])
        self.assertTrue(all(set(k[0])<=p.lines[0].glyphs for k in pool.items))

    def test_union_preserves_and_deduplicates(self):
        a={"candidate_id":"a","bbox_1000":[0,0,10,10],"glyph_refs":[[0,0,0,0]],"line_refs":[[0,0]],"channel":"D4"}
        b={"candidate_id":"b","bbox_1000":[20,20,30,30],"glyph_refs":[[0,1,0,0]],"line_refs":[[0,1]],"channel":"GLYPH_SUFFIX"}
        refs=[{"region_id":"a","bbox_1000":a["bbox_1000"]},{"region_id":"b","bbox_1000":b["bbox_1000"]}]
        r=assess(refs,[a],{"X":[b],"Y":[{**b,"candidate_id":"c"}]})
        self.assertEqual(r["after"]["matched"],2)
        self.assertEqual(r["after"]["candidates"],2)
        self.assertEqual(r["lost"],[])
        self.assertEqual(r["unique_additions"],{"X":1,"Y":0})

if __name__=="__main__":
    unittest.main()
