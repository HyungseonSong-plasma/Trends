import unittest
from .runner import overflow, polygon_bounds, bounds_diagnostics, scan_rows, choose, anchor_evidence


class AuditTests(unittest.TestCase):
    def test_overflow_preserved(self):
        box=[-1,2,105,100]
        self.assertEqual(overflow(box,100,100),[1,0,4,2])
        self.assertEqual(box,[-1,2,105,100])

    def test_polygon(self):
        self.assertEqual(polygon_bounds([[1,2,5,2,5,7,1,7]]),[1,2,5,7])
        self.assertIsNone(polygon_bounds([[1,2,3]]))

    def test_bounds_convention(self):
        row={"metadata":{"coco_width":100,"coco_height":100},"bboxes":[[90,20,15,10]],
             "category_id":[3],"segmentation":[[[90,20,105,20,105,30,90,30]]]}
        x,=bounds_diagnostics(row)
        self.assertEqual(x["polygon_xywh_max_delta"],0)
        self.assertEqual(x["raw_xywh"],[90,20,15,10])
        self.assertEqual(x["overflow_ltrb_order_left_top_right_bottom"],[0,0,5,0])

    def test_conflict_and_selection(self):
        def row(k,cat):
            return {"metadata":{"doc_category":"scientific_articles","page_hash":k},"category_id":[cat]}
        r=scan_rows([row("a",3),row("a",10),row("b",3),row("c",10)])
        self.assertEqual((r["scientific_positive"],r["scientific_negative"],r["annotation_conflicts"]),(1,1,1))
        self.assertEqual(choose([{"path":"a",**r}],1),["a"])

    def test_anchor_containment(self):
        row={"metadata":{"coco_width":100,"coco_height":100},"bboxes":[[10,10,20,20]],
             "category_id":[3],"pdf_cells":[[{"text":"alpha"},{"text":"beta"}]]}
        evidence=anchor_evidence(row,[(20,20,30,30,"alpha"),(90,90,100,100,"beta")],(100,100))
        self.assertEqual(evidence,{"formula_anchors":2,"formula_contained":1})


if __name__=="__main__":
    unittest.main()
