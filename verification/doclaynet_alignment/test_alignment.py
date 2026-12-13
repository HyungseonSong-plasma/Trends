import unittest
from .runner import iou,transform,classify_issue,anchor_metrics,metrics_summary


class AlignmentTests(unittest.TestCase):
    def test_iou(self):
        self.assertEqual(iou([0,0,10,10],[0,0,10,10]),1)
        self.assertAlmostEqual(iou([0,0,10,10],[5,0,15,10]),1/3)
        self.assertEqual(iou([0,0,0,10],[0,0,10,10]),0)

    def test_fixed_hypotheses(self):
        self.assertEqual(transform([10,20,30,40],"coco_xywh",(100,200),(200,100)),[20,10,80,30])
        self.assertEqual(transform([10,20,30,40],"pdf_xyxy",(100,200),(200,100)),[10,20,30,40])
        self.assertIsNone(transform([10,20,0,0],"pdf_xywh",(100,200),(200,100)))

    def test_source_consistency(self):
        issue={"kind":"OUTSIDE_CANVAS","raw_xywh":[90,20,15,10],"canvas":[100,100],
               "polygon_xywh_max_delta":0,"polygon_xyxy_max_delta":90,"overflow_ltrb_order_left_top_right_bottom":[0,0,5,0]}
        label,_=classify_issue(issue,150,.001,.001)
        self.assertEqual(label,"XYWH_POLYGON_AREA_AGREE_OUTSIDE_CANVAS")
        self.assertEqual(issue["raw_xywh"],[90,20,15,10])

    def test_alternative_convention(self):
        issue={"kind":"OUTSIDE_CANVAS","raw_xywh":[60,20,80,30],"canvas":[100,100],
               "polygon_xywh_max_delta":60,"polygon_xyxy_max_delta":0,"overflow_ltrb_order_left_top_right_bottom":[0,0,40,0]}
        self.assertEqual(classify_issue(issue,200,.001,.001)[0],"XYXY_CONVENTION_SUPPORTED")

    def test_anchor_denominators(self):
        row={"metadata":{"coco_width":100,"coco_height":100},"bboxes":[[0,0,50,50]],"category_id":[3],
             "pdf_cells":[[{"text":"alpha","bbox":[10,10,10,10]},{"text":"beta","bbox":[20,20,10,10]}]]}
        m=anchor_metrics(row,[(10,10,20,20,"alpha")],(100,100))["formula"]
        r=metrics_summary(m)
        self.assertEqual(r["match_coverage"],.5)
        self.assertEqual(r["word_containment_rate"],1)
        self.assertEqual(r["pdf_xywh_mean_iou"],1)
        self.assertIsNone(metrics_summary({})["word_containment_rate"])


if __name__=="__main__":
    unittest.main()
