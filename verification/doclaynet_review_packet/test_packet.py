import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from .runner import normalized_box
from .render_local import render
from verification.doclaynet_reference.runner import digest


class PacketTests(unittest.TestCase):
    def test_non_square_frame(self):
        self.assertEqual(normalized_box([10,20,30,40],[100,200]),[100,100,400,300])

    def test_outside_rejected(self):
        with self.assertRaises(ValueError):
            normalized_box([95,0,10,10],[100,100])

    def test_tiny_overflow_not_clamped(self):
        self.assertGreater(normalized_box([95,0,5.0000001,10],[100,100])[2],1000)

    def test_nonfinite_rejected(self):
        with self.assertRaises(ValueError):
            normalized_box([0,0,float("nan"),10],[100,100])

    def test_local_review_render(self):
        import pymupdf
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            pdf=root/"fixture.pdf"
            with pymupdf.open() as d:
                p=d.new_page(width=100,height=200)
                p.insert_text((10,30),"x = 2")
                d.save(pdf)
            before=pdf.read_bytes()
            page={"source":{"pdf_sha256":digest(before)},"pdf_points":[100,200],
                  "formula_regions":[{"bbox_1000":[100,100,500,200]}]}
            with self.assertRaisesRegex(ValueError,"rights acknowledgement"):
                render(page,pdf,root/"blocked")
            wrong={**page,"source":{"pdf_sha256":"wrong"}}
            with self.assertRaisesRegex(ValueError,"PDF identity mismatch"):
                render(wrong,pdf,root/"wrong",rights_acknowledged=True)
            render(page,pdf,root/"review",rights_acknowledged=True)
            self.assertEqual(pdf.read_bytes(),before)
            self.assertNotEqual((root/"review/01-original.png").read_bytes(),(root/"review/02-source-annotation-overlay.png").read_bytes())


if __name__=="__main__":
    unittest.main()
