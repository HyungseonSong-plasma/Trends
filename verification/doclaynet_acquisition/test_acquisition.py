import json
import unittest
from .runner import PLAN, validate_boxes, candidate_box, select_rows


def row(key, category, box=None):
    return {"metadata": {"coco_width": 100, "coco_height": 200, "page_hash": key, "doc_category": "scientific_articles"},
            "bboxes": [[10, 20, 30, 40] if box is None else box], "category_id": [category]}


class AcquisitionTests(unittest.TestCase):
    def test_transform_anisotropic(self):
        self.assertEqual(candidate_box([10, 20, 30, 40], (100, 200), (300, 400)), [30, 40, 120, 120])

    def test_invalid_boxes(self):
        for box in ([90, 0, 20, 2], [0, 0, 0, 2], [0, 0, float("nan"), 2]):
            with self.assertRaises(ValueError):
                validate_boxes(row("x", 3, box))
        with self.assertRaises(ValueError):
            validate_boxes(row("x", 12))

    def test_selection_and_duplicates(self):
        selected, report = select_rows([row("a", 3), row("a", 3), row("b", 10), row("c", 3), row("d", 3, [99, 0, 2, 2])], 1)
        self.assertEqual(selected, {0: "formula_positive", 2: "formula_negative"})
        self.assertEqual(report["counts"]["duplicate_page_rows"], 1)
        self.assertEqual(report["counts"]["invalid_rows"], 1)

    def test_scope(self):
        plan = json.loads(PLAN.read_text())
        self.assertEqual(len(plan["source"]["revision"]), 40)
        shard, = plan["source"]["shards"]
        self.assertEqual(shard["split"], "train")
        self.assertEqual(len(shard["sha256"]), 64)
        self.assertEqual(plan["acceptance"]["holdout"], "NOT_EVALUATED")


if __name__ == "__main__":
    unittest.main()
