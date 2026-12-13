import unittest
from hashlib import sha256
import pymupdf
from reader.glyph_evidence import font_key,font_options,TextObservation,pair,integrate,path_observation

def obs(i,text="a",font="CMR10",xy=(10.,20.)):
    return TextObservation(str(i),text,font,xy,(10.,10.,15.,20.),None,None,10.,None,None)
def font(name):
    return (1,"pfa","Type1",name,"F1","",0)

class EvidenceTests(unittest.TestCase):
    def test_subset_exact_and_ambiguity(self):
        self.assertEqual(font_key("ABCDEF+CMR10"),"CMR10")
        self.assertEqual(font_key("abcDEF+CMR10"),"abcDEF+CMR10")
        self.assertEqual(font_options("CMR10",[font("ABCDEF+CMR10")]),("SUBSET_NAME",(0,)))
        self.assertEqual(font_options("CMR10",[font("ABCDEF+CMR10"),font("GHIJKL+CMR10")]),("SUBSET_NAME",(0,1)))
        self.assertEqual(font_options("CMR10",[font("ABCDEF+CMR10"),font("CMR10")]),("EXACT_NAME",(1,)))
    def test_disagreement_is_not_filtered(self):
        links=pair([obs("t","a")],[obs("r","b","ABCDEF+CMR10")])
        self.assertEqual((links[0].status,links[0].unicode_relation),("MUTUAL_UNIQUE","DISAGREE"))
    def test_mutual_uniqueness(self):
        links=pair([obs("t1"),obs("t2")],[obs("r")])
        self.assertEqual([l.status for l in links],["AMBIGUOUS","AMBIGUOUS"])
        links=pair([obs("t")],[obs("r1"),obs("r2")])
        self.assertEqual(links[0].status,"AMBIGUOUS")
        self.assertEqual(pair([obs("t")],[obs("r",xy=(10.1,20.))])[0].status,"UNMATCHED")
    def test_degenerate_paths(self):
        with pymupdf.open() as doc:
            p=doc.new_page()
            p.draw_line((20,30),(80,30))
            r=path_observation(0,p.get_drawings()[0])
            self.assertEqual(r.status,"DEGENERATE_BOUNDS")
            self.assertEqual(r.geometry,(1,20,30,80,30))
            self.assertGreater(r.width,0)
    def test_bundle_native_fixture(self):
        with pymupdf.open() as doc:
            p=doc.new_page()
            p.insert_text((20,30),"x = 2")
            p.draw_line((20,45),(50,45))
            a=integrate(p,"a"*64)
            b=integrate(p,"a"*64)
            self.assertEqual(a.id,b.id)
            c=dict(a.counts)
            self.assertEqual(len(a.trace),c["all_trace"])
            self.assertEqual(len(a.raw),c["all_raw"])
            self.assertEqual(c["path_DEGENERATE_BOUNDS"],1)
            self.assertEqual(c["rejected_drawing_geometry"],1)
            self.assertEqual(len(a.paths),1)
            self.assertGreater(c["raw_link_MUTUAL_UNIQUE"],0)

if __name__=="__main__":unittest.main()
