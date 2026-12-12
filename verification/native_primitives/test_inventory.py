import unittest
from dataclasses import replace
import pymupdf
from reader.pdf_reader import PDFReader
from .inventory import build,verify,statistics

def char(c,x,y=10,b=None):
    return {'c':c,'origin':(x,y),'bbox':b if b is not None else (x,y-8,x+5,y+2)}
def span(chars,font='Test',size=10):
    return {'font':font,'size':size,'flags':0,'color':0,'ascender':1.,'descender':-.2,'chars':chars}
def detail(spans,direction=(1,0)):
    return {'blocks':[{'lines':[{'dir':direction,'wmode':0,'spans':spans}]}]}
class InventoryTests(unittest.TestCase):
    def test_span_space_partition(self):
        d=detail([span([char('a',10),char(' ',15),char('b',20)]),span([char('c',25)],'Other')])
        inv=build(d,[],100,100);self.assertTrue(verify(inv,d,[],100,100))
        self.assertEqual(len(inv.glyphs),4);self.assertEqual(len(inv.runs),3)
        self.assertEqual(inv.glyphs[1].reasons,('WHITESPACE',))
        self.assertEqual(inv.spans[1].font,'Other')
    def test_gap_and_baseline(self):
        d=detail([span([char('a',10),char('b',15),char('c',40),char('d',45,15)])])
        inv=build(d,[],100,100)
        self.assertEqual([len(r.refs) for r in inv.runs],[2,1,1])
    def test_invalid_not_dropped(self):
        d=detail([span([char('a',10),char('b',20,b=(20,10,20,12)),char('c',110)])],(0,1))
        inv=build(d,[],100,100)
        self.assertEqual(len(inv.glyphs),3);self.assertFalse(inv.runs)
        self.assertIn('INVALID_BBOX',inv.glyphs[1].reasons)
        self.assertIn('OUTSIDE_CROP',inv.glyphs[2].reasons)
        self.assertTrue(all('NONHORIZONTAL' in g.reasons for g in inv.glyphs))
    def test_field_mutation(self):
        d=detail([span([char('a',10)])]);inv=build(d,[],100,100)
        with self.assertRaises(ValueError):verify(replace(inv,glyphs=(replace(inv.glyphs[0],origin=(0,0)),)),d,[],100,100)
        with self.assertRaises(ValueError):verify(replace(inv,runs=()),d,[],100,100)
    def test_vector_items(self):
        paths=[{'rect':pymupdf.Rect(10,10,20,10),'seqno':4,'width':1.,'items':[('l',pymupdf.Point(10,10),pymupdf.Point(20,10))]},
          {'rect':pymupdf.Rect(10,10,20,20),'seqno':5,'items':[('c',*[pymupdf.Point(i,i) for i in range(10,14)]),('re',pymupdf.Rect(10,10,20,20),1),('qu',pymupdf.Quad(pymupdf.Rect(10,10,20,20).quad))]}]
        d=detail([]);inv=build(d,paths,100,100);self.assertTrue(verify(inv,d,paths,100,100))
        self.assertEqual(statistics(inv)['degenerate_vector_paths'],1)
        self.assertEqual(inv.vectors[1].kinds,('c','re','qu'))
    def test_actual_pdf_roundtrip(self):
        with pymupdf.open() as doc:
            p=doc.new_page(width=200,height=200)
            p.insert_text((20,30),'Test',fontsize=12,fontname='helv')
            p.insert_text((50,30),'x',fontsize=10,fontname='tiit')
            p.insert_text((60,25),'2',fontsize=7)
            p.draw_line((50,35),(70,35),width=.5)
            p.draw_rect((100,100,130,130))
            data=doc.tobytes()
        with pymupdf.open(stream=data,filetype='pdf') as doc:
            p=doc[0];d=PDFReader._detail(p);v=p.get_drawings()
            inv=build(d,v,200,200)
            self.assertTrue(verify(inv,d,v,200,200))
            self.assertEqual(inv,build(PDFReader._detail(p),p.get_drawings(),200,200))
            self.assertEqual(len(inv.vectors),2)
            self.assertEqual(len(inv.glyphs),sum(len(s['chars']) for b in d['blocks'] for l in b.get('lines',[]) for s in l['spans']))
