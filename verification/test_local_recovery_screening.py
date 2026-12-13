import json
import unittest
from verification.local_recovery_screening import PLAN,configs,source_features,passes_recovery,select_additions,union,trial_page,choose
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import Feature
from verification.doclaynet_bands.runner import evaluate

class ScreeningTests(unittest.TestCase):
    def fixture(self):
        gs=tuple(Feature((0,i,0,0),(10+20*i,10,20+20*i,20),(10+20*i,20),role) for i,role in enumerate(("symbol","relation","operator")))
        ls=tuple(Line((0,i),g.bbox,frozenset({g.ref}),None,False,i,True,True,False,(g,)) for i,g in enumerate(gs))
        p=SourcePage("fixture",1,100,100,None,ls,(),())
        def q(i,name):
            return {"candidate_id":str(i),"bbox_1000":[100+200*i,100,200+200*i,200],"glyph_refs":[gs[i].ref],"line_refs":[ls[i].ref],"channel":name}
        base=[q(0,"D4")]
        channels={"STRICT_WORD_RESCUE":[],"HALF_COLUMN":[q(1,"HALF_COLUMN")],"GLYPH_SUFFIX":[q(1,"GLYPH_SUFFIX"),q(2,"GLYPH_SUFFIX")]}
        refs=[{"region_id":str(i),"bbox_1000":q(i,"x")["bbox_1000"]} for i in range(3)]
        return p,base,channels,refs

    def test_all_fixed_profiles_and_direct_parity(self):
        p,base,channels,refs=self.fixture()
        cs=configs(json.loads(PLAN.read_text()))
        self.assertEqual(len(cs),840)
        rows=trial_page(p,refs,base,channels,cs)
        for c,t in zip(cs,rows,strict=True):
            qs,_=union(base,select_additions(p,channels,c))
            direct,_=evaluate(refs,qs)
            self.assertEqual(t["candidates"],len(qs))
            self.assertEqual(t["matched"],direct["matched"])
            self.assertEqual(qs[0],base[0])

    def test_glyph_subset_seed_not_whole_line(self):
        p,base,channels,refs=self.fixture()
        fs=source_features(p,channels)
        c={"suffix_seed":"relation","suffix_max_glyphs":8}
        self.assertTrue(passes_recovery("GLYPH_SUFFIX",fs["GLYPH_SUFFIX"][0],c))
        self.assertFalse(passes_recovery("GLYPH_SUFFIX",fs["GLYPH_SUFFIX"][1],c))

    def test_selection_requires_full_recovery(self):
        p,base,channels,refs=self.fixture()
        cs=configs(json.loads(PLAN.read_text()))
        rows=trial_page(p,refs,base,channels,cs)
        chosen,_=choose(cs,[{"annotations":3,"trials":rows}])
        self.assertEqual(chosen["matched"],3)
        self.assertEqual(chosen["added"],2)
        self.assertEqual(chosen["lost"],[])

if __name__=="__main__":
    unittest.main()
