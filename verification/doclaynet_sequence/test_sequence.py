import unittest
from .runner import recover,baseline_spans
from verification.doclaynet_characters.runner import native_lines


def raw(text):
    return {"blocks":[{"lines":[{"spans":[{"chars":[{"c":c,"bbox":[i*10,0,i*10+10,10]} for i,c in enumerate(text)]}]}]}]}


def group(*texts):
    return [{"text":t,"bbox":[0,0,10,10]} for t in texts]


class SequenceTests(unittest.TestCase):
    def test_long_repeat_gap(self):
        g=[group("A",*["x"]*12,"B")]
        lines=native_lines(raw("A"+"x"*12+"B"))
        base,new,recovered,d=recover(g,lines)
        self.assertGreater(len(recovered),0)
        self.assertTrue(all(v[0]=="MATCHED" for v in new.values()))
        self.assertEqual(sum(v[0]=="MATCHED" for v in new.values())-sum(v[0]=="MATCHED" for v in base.values()),len(recovered))

    def test_text_mismatch(self):
        g=[group("A",*["x"]*12,"B")]
        base,new,recovered,d=recover(g,native_lines(raw("A"+"x"*6+"z"+"x"*6+"B")))
        self.assertFalse(recovered)
        self.assertGreater(d.get("text_mismatch",0),0)

    def test_no_anchors(self):
        base,new,recovered,d=recover([group("x","x")],native_lines(raw("xxxx")))
        self.assertFalse(recovered)
        self.assertEqual(base,new)

    def test_no_cross_line(self):
        lines=native_lines({"blocks":[raw("A"+"x"*6)["blocks"][0],raw("x"*6+"B")["blocks"][0]]})
        base,new,recovered,d=recover([group("A",*["x"]*12,"B")],lines)
        self.assertFalse(recovered)

    def test_preserve_baseline(self):
        groups=[group("A",*["x"]*12,"B")]
        lines=native_lines(raw("A"+"x"*12+"B"))
        base,spans=baseline_spans(groups,lines)
        _,new,_,_=recover(groups,lines)
        self.assertTrue(all(new[k]==base[k] for k in spans))

    def test_geometry_independence(self):
        g=[group("A",*["x"]*12,"B")]
        lines=native_lines(raw("A"+"x"*12+"B"))
        a=recover(g,lines)[2]
        for c in g[0]:
            c["bbox"]=[999,999,1,1]
        self.assertEqual(a,recover(g,lines)[2])


if __name__=="__main__":
    unittest.main()
