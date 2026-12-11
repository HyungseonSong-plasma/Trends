import unittest
from dataclasses import replace
import json
from core.contracts import Page, PageGeometry, RawBlock, TextFragment
from document.evidence import Evidence, canonical, digest
from document.integrated_parser import IntegratedParser
from document.tables import extract_tables


def fixture(texts=(('Parameter','Value'),('Radius','20 mm'),('Time','2ns')), raster=False):
    g=PageGeometry(0,(0,0,200,200),(0,0,200,200),(0,0,200,200))
    blocks=[RawBlock(0,'text',(10,10,130,18),'Table 1. Parameters')]
    lines=[]; fragments=[]
    for i,row in enumerate(texts):
        for j,text in enumerate(row):
            x=10+60*j;y=24+i*12;box=(x,y,x+40,y+10)
            chars=[{'c':c,'bbox':(x+k*40/max(1,len(text)),y,x+(k+1)*40/max(1,len(text)),y+10)} for k,c in enumerate(text)]
            fragments.append(TextFragment((0,len(lines),0),box));lines.append({'spans':[{'chars':chars}]})
            blocks.append(RawBlock(len(blocks),'text',box,text))
    if raster:blocks.append(RawBlock(len(blocks),'raster_image',(10,24,110,58)))
    p=Page(1,'',g,tuple(blocks)); d={'blocks':[{'lines':lines}]}
    parser=IntegratedParser();doc,_,e=parser.parse('s','r',(p,),((p,d,tuple(fragments)),))
    return doc,(p,),parser.configuration(),e


def change(args, edit):
    doc,pages,conf,e=args
    m=json.loads(e.manifest);r=json.loads(e.pages[0]);edit(r)
    s=canonical(r);m['page_sha256']=[digest(s)]
    return doc,pages,conf,Evidence(canonical(m),(s,))


def grid(r):return next(x['grid'] for x in r['semantic']['regions'] if x['kind']=='table' and x['grid'])


class TableTests(unittest.TestCase):
    def test_exact_native_cells_and_header(self):
        args=fixture();t,=extract_tables(*args)
        self.assertEqual(t.shape,(3,2));self.assertEqual(t.status,'PROVISIONAL')
        self.assertEqual([c.native_text for c in t.cells],['Parameter','Value','Radius','20 mm','Time','2ns'])
        self.assertEqual(t.cells[0].role,'HEADER_CANDIDATE');self.assertEqual(t.cells[3].header,(0,1))
        self.assertEqual(t.cells[3].unit_text_candidate,'mm');self.assertEqual(t.cells[5].unit_text_candidate,'ns')
        self.assertEqual(t.cells[3].glyph_refs,tuple((0,3,0,i) for i in range(5)))
        self.assertTrue(all(c.row_span is None and c.column_span is None for c in t.cells))
        self.assertEqual(t.record_sha256,digest(args[-1].pages[0]))
    def test_raster(self):
        args=fixture((),raster=True);t,=extract_tables(*args)
        self.assertEqual((t.representation,t.status,t.shape,t.cells),('RASTER','NEEDS_OCR',None,()))
        self.assertEqual(t.raw_ordinals,(1,))
    def test_no_caption(self):
        args=fixture();new=change(args,lambda r:r['semantic']['regions'][0].update(kind='unknown'))
        self.assertEqual(extract_tables(*new),())
    def test_duplicate_ref(self):
        def edit(r):g=grid(r);g['rows'][1][0]=g['rows'][0][0]
        with self.assertRaisesRegex(ValueError,'fragment reference'):extract_tables(*change(fixture(),edit))
    def test_nonrectangular(self):
        t,=extract_tables(*change(fixture(),lambda r:grid(r)['rows'][1].pop()))
        self.assertEqual((t.shape,t.cells,t.status),(None,(),'INCOMPLETE'))
        self.assertTrue(t.unassigned_glyph_refs)
    def test_missing_glyphs(self):
        def edit(r):r['fragments'][3]['bbox']=[80,35,81,36]
        t,=extract_tables(*change(fixture(),edit));self.assertEqual(t.status,'INCOMPLETE');self.assertTrue(t.unassigned_glyph_refs)
    def test_numeric_header_not_assumed(self):
        t,=extract_tables(*fixture((('1','2'),('3','4'),('5','6'))))
        self.assertTrue(all(c.header is None and c.role=='UNKNOWN' for c in t.cells))
    def test_competing_cells(self):
        def edit(r):
            g=grid(r);ref=g['rows'][0][0]
            f=next(f for f in r['fragments'] if f['source']==ref)
            r['fragments'].append({**f,'source':[0,0,1]})
            g['rows'][0][1]=[0,0,1]
        t,=extract_tables(*change(fixture(),edit))
        self.assertEqual(t.status,'AMBIGUOUS')
        self.assertEqual(t.cells[0].glyph_refs,t.cells[1].glyph_refs)
    def test_outside_grid(self):
        def edit(r):r['fragments'][0]['bbox']=[1,1,2,2]
        with self.assertRaisesRegex(ValueError,'outside region'):extract_tables(*change(fixture(),edit))
    def test_hybrid_candidate(self):
        def edit(r):
            for region in r['semantic']['regions']:
                region['kind']='table' if region['grid'] else 'unknown'
        t,=extract_tables(*change(fixture(raster=True),edit))
        self.assertEqual((t.representation,t.status),('HYBRID_CANDIDATE','INCOMPLETE'))
        self.assertTrue(t.raw_ordinals)
    def test_hash_mismatch(self):
        doc,pages,conf,e=fixture()
        with self.assertRaisesRegex(ValueError,'manifest mismatch'):extract_tables(doc,pages,conf,replace(e,pages=(e.pages[0]+' ',)))
    def test_wrong_raw(self):
        doc,pages,conf,e=fixture()
        with self.assertRaisesRegex(ValueError,'raw snapshot mismatch'):extract_tables(doc,(replace(pages[0],text='changed'),),conf,e)

if __name__=='__main__':unittest.main()
