import unittest
from verification.recall_screening.screen import Features
from .runner import combine,summarize_page,area_summary,selected_profile

BASE={"id":869,"max_lines":24,"seed":"strict_or_label","mean_words":1,"blocked":"not_all_blocked","gutter":"all","labels":"at_most_one"}
ALT={**BASE,"id":268,"max_lines":4,"seed":"all","mean_words":2,"blocked":"all"}


def q(i,box,stages):
    return {"candidate_id":str(i),"bbox_1000":box,"glyph_refs":[[0,i,0,0]],"line_refs":[[0,i]],"stages":stages}


class IntegrationTests(unittest.TestCase):
    def fixture(self):
        qs=[q(0,[0,0,10,10],["D3","D4"]),q(1,[20,20,30,30],["D3"])]
        fs=[Features(1,True,True,0,0,0,True),Features(1,False,False,0,0,0,True)]
        band=q(2,[40,40,50,50],[])
        band.pop("stages")
        refs=[{"region_id":str(i),"bbox_1000":x["bbox_1000"]} for i,x in enumerate(qs+[band])]
        return refs,qs,fs,[band]

    def test_three_channels(self):
        _,qs,fs,bands=self.fixture()
        fused=combine(qs,fs,BASE,ALT,bands)
        self.assertEqual([r["channel"] for r in fused],["D4","ADDITIVE_SCREENING","VERTICAL_BAND_UNCLASSIFIED"])

    def test_integrated_match(self):
        refs,qs,fs,bands=self.fixture()
        reports,_,traces,_=summarize_page(refs,qs,fs,BASE,ALT,bands)
        self.assertEqual(reports["INTEGRATED"]["matched"],3)
        self.assertEqual(reports["R1D18"]["matched"],2)
        self.assertEqual(traces[2]["matched_channel"],"VERTICAL_BAND_UNCLASSIFIED")

    def test_duplicate_rejected(self):
        _,qs,fs,_=self.fixture()
        with self.assertRaisesRegex(ValueError,"duplicates"):
            combine(qs,fs,BASE,ALT,[qs[0]])

    def test_area_accounting(self):
        a=area_summary([{"channel":"band","bbox_1000":[0,0,1000,500]}])
        self.assertEqual(a["band"]["area_ge_half_page"],1)
        self.assertEqual(a["band"]["max_area_fraction"],.5)

    def test_missing_selection_blocks(self):
        row={"config":{"id":0},"candidates":10,"negative_candidates":0,"covered":1,"matched":1,"lost":[]}
        report={"adoption":"BLOCKED","default_changed":False,"trial_count":1,"trials":[row],"selected":None}
        with self.assertRaisesRegex(ValueError,"integration blocked"):
            selected_profile(report,[{"id":0}],2)


if __name__=="__main__":
    unittest.main()
