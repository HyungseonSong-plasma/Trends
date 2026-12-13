import unittest
from .runner import correspond,evaluate,map_box
from verification.doclaynet_characters.runner import native_lines


def raw(text):
    return {"blocks":[{"lines":[{"spans":[{"chars":[{"c":c,"bbox":[i*10,0,i*10+10,10]} for i,c in enumerate(text)]}]}]}]}


def group(*texts):
    return [{"text":t,"bbox":[0,0,10,10]} for t in texts]


class ContextTests(unittest.TestCase):
    def test_repeat_resolved_by_context(self):
        m=correspond([group("x","+","x","=","y")],native_lines(raw("x+x=y")))
        self.assertEqual([m[(0,i)][0] for i in range(5)],["MATCHED"]*5)
        self.assertNotEqual(m[(0,0)][1],m[(0,2)][1])

    def test_repeated_context_not_forced(self):
        m=correspond([group("x","+","x")],native_lines(raw("x+xx+x")))
        self.assertTrue(all(v[0]!="MATCHED" for v in m.values()))

    def test_cross_region_collision(self):
        m=correspond([group("abc"),group("bc")],native_lines(raw("abc")))
        self.assertEqual(m[(0,0)][0],"GLYPH_COLLISION")
        self.assertEqual(m[(1,0)][0],"GLYPH_COLLISION")

    def test_glyph_boundary(self):
        m=correspond([group("f","i","x")],native_lines(raw("ﬁx")))
        self.assertNotEqual(m[(0,0)][0],"MATCHED")
        self.assertNotEqual(m[(0,1)][0],"MATCHED")

    def test_geometry_not_used_for_matching(self):
        a=group("abc")
        b=[{"text":"abc","bbox":[999,999,1,1]}]
        lines=native_lines(raw("abc"))
        self.assertEqual(correspond([a],lines),correspond([b],lines))

    def test_crop_fixed_transform(self):
        self.assertEqual(map_box([10,20,10,20],(100,100),(200,200),(5,10)),[15,30,35,70])


if __name__=="__main__":
    unittest.main()
