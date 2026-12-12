import unittest,io
import pymupdf
from PIL import Image
from .runner import box_options,align,load,PLAN
class PilotTests(unittest.TestCase):
    def test_box_conventions(self):
        polygon=[[10,20,40,20,40,60,10,60]]
        self.assertEqual(box_options([10,20,30,40],polygon,1200,100,100),{'xywh':(10,20,40,60)})
        self.assertEqual(box_options([10,20,40,60],polygon,1200,100,100),{'xyxy':(10,20,40,60)})
        self.assertEqual(box_options([10,20,30,40],polygon,999,100,100),{})
    def test_raster(self):
        with pymupdf.open() as doc:
            p=doc.new_page(width=200,height=200);p.insert_text((20,30),'Math test',fontsize=15);p.draw_rect((25,50,100,100),fill=(0,0,0))
            pix=p.get_pixmap(matrix=pymupdf.Matrix(2,2),alpha=False)
            self.assertTrue(align(p,pix.tobytes('png'),400,400)['pass'])
            im=Image.new('L',(400,400),255);f=io.BytesIO();im.save(f,format='PNG')
            self.assertFalse(align(p,f.getvalue(),400,400)['pass'])
    def test_plan(self):
        s=load(PLAN)['source']
        self.assertTrue(s['path'].startswith('data/train-'))
        self.assertEqual(s['class_id'],3);self.assertEqual(len(s['sha256']),64)
