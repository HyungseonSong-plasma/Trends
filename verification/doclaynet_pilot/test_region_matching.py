"""Synthetic fixtures only; exhaustive oracle for small assignment graphs."""
import itertools
import random
import unittest
from fractions import Fraction
from .region_matching import evaluate, matching


class RegionMatchingTests(unittest.TestCase):
    def test_cardinality_over_greedy(self):
        r=evaluate([(0,0,10,10),(4,0,14,10)],[(2,0,12,10),(0,0,8,10)])
        self.assertEqual(r["strict"]["tp"],2)
        self.assertEqual([(x["reference_index"],x["prediction_index"]) for x in r["strict"]["matches"]],[(0,1),(1,0)])

    def test_merge(self):
        r=evaluate([(0,0,10,10),(10,0,20,10),(20,0,30,10)],[(0,0,30,10)])
        self.assertEqual((r["strict"]["tp"],r["strict"]["fp"],r["strict"]["fn"]),(0,1,3))
        self.assertEqual(r["coverage"]["reference_coverage"],1)
        self.assertEqual(r["coverage"]["prediction_coverage"],1)
        self.assertEqual(r["diagnostics"]["merge_prediction_indices"],[0])

    def test_split(self):
        r=evaluate([(0,0,30,10)],[(0,0,10,10),(10,0,20,10),(20,0,30,10)])
        self.assertEqual((r["strict"]["tp"],r["strict"]["fp"],r["strict"]["fn"]),(0,3,1))
        self.assertEqual(r["coverage"]["reference_coverage"],1)
        self.assertEqual(r["diagnostics"]["split_reference_indices"],[0])

    def test_duplicate_union(self):
        r=evaluate([(0,0,10,10)],[(0,0,10,10),(0,0,10,10)])
        self.assertEqual(r["strict"]["fp"],1)
        self.assertEqual(r["coverage"]["prediction_union_area"],100)
        self.assertEqual(r["coverage"]["intersection_union_area"],100)

    def test_threshold_inclusive(self):
        r=evaluate([(0,0,10,10)],[(0,0,5,10)])
        self.assertEqual(r["strict"]["tp"],1)
        self.assertEqual(r["coverage"]["reference_coverage"],.5)

    def test_empty(self):
        for refs,preds in [([],[]),([],[(0,0,1,1)]),([(0,0,1,1)],[])]:
            r=evaluate(refs,preds)
            self.assertEqual(r["strict"]["tp"],0)
            self.assertEqual(r["strict"]["fp"],len(preds))
            self.assertEqual(r["strict"]["fn"],len(refs))
            self.assertEqual(r["strict"]["recall"],0 if refs else None)
            self.assertEqual(r["strict"]["precision"],0 if preds else None)

    def test_bad_coordinates(self):
        for x in [(0,0,0,1),(0,0,float("nan"),1),(True,0,2,2)]:
            with self.assertRaises(ValueError):
                evaluate([x],[])

    def test_touching_is_not_overlap(self):
        r=evaluate([(0,0,1,1)],[(1,0,2,1)])
        self.assertEqual(r["coverage"]["intersection_union_area"],0)
        self.assertEqual(r["diagnostics"]["split_reference_indices"],[])

    def test_exhaustive_small_oracle(self):
        rng=random.Random(20261212)
        for _ in range(200):
            n,m=rng.randint(0,4),rng.randint(0,4)
            weights={(i,j):Fraction(rng.randint(5,10),10) for i in range(n) for j in range(m) if rng.random()<.65}
            best=(0,Fraction(0))
            for choices in itertools.product(range(-1,m),repeat=n):
                edges=[(i,j) for i,j in enumerate(choices) if j>=0]
                if len({j for i,j in edges})!=len(edges) or any(e not in weights for e in edges):
                    continue
                best=max(best,(len(edges),sum((weights[e] for e in edges),Fraction(0))))
            actual=matching(weights,n,m)
            self.assertEqual((len(actual),sum((w for i,j,w in actual),Fraction(0))),best)
            self.assertEqual(len({i for i,j,w in actual}),len(actual))
            self.assertEqual(len({j for i,j,w in actual}),len(actual))
            self.assertEqual(actual,matching(weights,n,m))


if __name__=="__main__":
    unittest.main()
