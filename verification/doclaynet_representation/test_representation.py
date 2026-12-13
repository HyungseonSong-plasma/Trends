import unittest
from collections import Counter
from .runner import wrapper,project,representation,bag_delta


class RepresentationTests(unittest.TestCase):
    def test_wrapped_projection(self):
        s,m=project(r"$\alpha_{x}^2$")
        self.assertEqual(s,"αx2")
        self.assertEqual(m["known_commands"],1)
        self.assertEqual(m["wrapped_cells"],1)

    def test_unwrapped_unchanged(self):
        s,m=project("price $5 and x_y")
        self.assertEqual(s,"price$5andx_y")
        self.assertEqual(m["wrapped_cells"],0)

    def test_unknown_preserved(self):
        s,m=project(r"$\unknown{x}$")
        self.assertEqual(s,r"\unknownx")
        self.assertEqual(m["unknown_commands"],1)

    def test_multiple_wrappers_rejected(self):
        self.assertIsNone(wrapper("$x$ and $y$")[0])

    def test_escaped_wrapper(self):
        self.assertEqual(project(r"\[\beta\]")[0],"β")

    def test_deficit_accounting(self):
        d=representation([{"text":r"$\alpha$"}],Counter("α"),Counter("α"))
        self.assertEqual(d["primary"]["projected_deficit"],0)
        self.assertGreater(d["primary"]["deficit_reduction"],0)
        self.assertEqual(d["lexical"]["added_codepoints"],1)

    def test_no_engine_evidence(self):
        self.assertIsNone(representation([{"text":"x"}],None,None)["primary"])

    def test_deficit_increase_retained(self):
        self.assertEqual(bag_delta(Counter("a"),Counter("b"),Counter("a"))["deficit_increase"],1)


if __name__=="__main__":
    unittest.main()
