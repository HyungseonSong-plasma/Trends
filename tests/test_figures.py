import unittest
from dataclasses import replace
import json
from core.contracts import Page, PageGeometry, RawBlock
from document.evidence import Evidence, canonical, digest
from document.integrated_parser import IntegratedParser
from document.figures import extract_figures


def fixture(caption='Fig. 1. Curves (a) and (b).', marker='(a)', caption_glyphs=True):
    g=PageGeometry(0,(0,0,200,200),(0,0,200,200),(0,0,200,200))
    cb=(20,115,160,125); ib=(20,20,160,110); mb=(30,30,60,40)
    raw=Page(1,'',g,(RawBlock(0,'text',cb,caption),RawBlock(1,'raster_image',ib),RawBlock(2,'text',mb,marker)))
    def line(box,text):
        x,y,r,b=box
        return {'spans':[{'chars':[{'c':c,'bbox':(x+i*(r-x)/len(text),y,x+(i+1)*(r-x)/len(text),b)} for i,c in enumerate(text)]}]}
    detail={'blocks':[{'lines':[line(cb,caption)] if caption_glyphs else []},{'lines':[line(mb,marker)]}]}
    parser=IntegratedParser();doc,_,e=parser.parse('s','r',(raw,),((raw,detail,()),))
    return doc,(raw,),parser.configuration(),e


def edit(args, change, manifest_change=None):
    doc,pages,conf,e=args
    m=json.loads(e.manifest);r=json.loads(e.pages[0]);change(r)
    s=canonical(r);m['page_sha256']=[digest(s)]
    if manifest_change:manifest_change(m)
    return doc,pages,conf,Evidence(canonical(m),(s,))


def region(r):return next(x for x in r['semantic']['regions'] if x['kind']=='figure')


class FigureTests(unittest.TestCase):
    def test_exact_source(self):
        args=fixture();f,=extract_figures(*args)
        self.assertEqual((f.raw_run_id,f.structure_run_id,f.page,f.image_ordinals,f.bbox),('r','s',1,(1,),(20,20,160,110)))
        c,=f.captions
        self.assertEqual((c.raw_ordinal,c.label,c.raw_text,c.mapping),(0,'1','Fig. 1. Curves (a) and (b).','MATCH_NONWHITESPACE'))
        self.assertEqual(c.glyph_refs,tuple((0,0,0,i) for i in range(len(c.raw_text))))
        self.assertEqual(f.record_sha256,digest(args[-1].pages[0]));self.assertEqual(f.status,'PROVISIONAL')

    def test_panel_mentions_not_geometry(self):
        f,=extract_figures(*fixture());c,=f.captions;t,=f.figure_text
        self.assertEqual(c.panel_mentions,('a','b'));self.assertEqual(t.panel_marker_candidate,'a')
        self.assertEqual(t.glyph_refs,((1,0,0,0),(1,0,0,1),(1,0,0,2)))
        self.assertEqual((f.axes,f.legend,f.panel_geometry),('NOT_EVALUATED',)*3)

    def test_native_text_not_axis_or_legend(self):
        f,=extract_figures(*fixture(marker='time (ns)'))
        self.assertEqual(f.figure_text[0].native_text,'time (ns)');self.assertIsNone(f.figure_text[0].panel_marker_candidate)
        self.assertEqual(f.axes,'NOT_EVALUATED')

    def test_no_caption_glyphs(self):
        f,=extract_figures(*fixture(caption_glyphs=False))
        self.assertEqual((f.status,f.captions[0].mapping),('INCOMPLETE','NO_GLYPHS'))

    def test_unknown_not_promoted(self):
        self.assertEqual(extract_figures(*fixture(caption='Ordinary text.')),())

    def test_bad_image_reference(self):
        with self.assertRaisesRegex(ValueError,'image reference'):
            extract_figures(*edit(fixture(),lambda r:region(r).update(raw_ordinals=[2])))

    def test_outside_image(self):
        with self.assertRaisesRegex(ValueError,'outside figure'):
            extract_figures(*edit(fixture(),lambda r:region(r).update(bbox=[20,20,50,50])))

    def test_ambiguous_ownership(self):
        def change(m):next(n for n in m['nodes'] if n['source_kind']=='raw' and n['source_index']==0).update(parent=None)
        f,=extract_figures(*edit(fixture(),lambda r:None,change));self.assertEqual(f.status,'AMBIGUOUS')

    def test_record_tamper(self):
        doc,pages,conf,e=fixture()
        with self.assertRaisesRegex(ValueError,'manifest mismatch'):
            extract_figures(doc,pages,conf,replace(e,pages=(e.pages[0]+' ',)))

    def test_raw_tamper(self):
        doc,pages,conf,e=fixture()
        with self.assertRaisesRegex(ValueError,'raw snapshot mismatch'):
            extract_figures(doc,(replace(pages[0],text='changed'),),conf,e)

    def test_multiple_options(self):
        f,=extract_figures(*edit(fixture(),lambda r:region(r).update(caption_options=[0,2])))
        self.assertEqual(f.status,'AMBIGUOUS');self.assertEqual(len(f.captions),2)

    def test_duplicate_image(self):
        with self.assertRaisesRegex(ValueError,'Invalid figure region'):
            extract_figures(*edit(fixture(),lambda r:region(r).update(raw_ordinals=[1,1])))

    def test_caption_continuation_is_not_merged(self):
        def change(m):m['continuations'].append({'kind':'caption','page':1,'blocks':[0,2],'reason':'test'})
        f,=extract_figures(*edit(fixture(),lambda r:None,change))
        self.assertEqual(f.captions[0].continuation_options,(2,))
        self.assertEqual(f.captions[0].raw_text,'Fig. 1. Curves (a) and (b).')

    def test_invalid_continuation(self):
        def change(m):m['continuations'].append({'kind':'caption','page':1,'blocks':[0,1],'reason':'test'})
        with self.assertRaisesRegex(ValueError,'Invalid figure caption continuation'):
            extract_figures(*edit(fixture(),lambda r:None,change))

    def test_caption_overlap_not_unique(self):
        f,=extract_figures(*edit(fixture(),lambda r:region(r).update(bbox=[20,20,160,130])))
        self.assertEqual(f.status,'AMBIGUOUS')

    def test_shared_glyph_source(self):
        doc,pages,conf,e=fixture()
        raw=pages[0]
        # A second distinct image/caption occurrence with same geometry. The
        # unmodified parser abstains; deliberately supply overlapping hypotheses.
        p=replace(raw,blocks=raw.blocks+(replace(raw.blocks[0],ordinal=3),replace(raw.blocks[1],ordinal=4)))
        detail=json.loads(e.pages[0])['detail'];parser=IntegratedParser()
        doc,_,e=parser.parse('s','r',(p,),((p,detail,()),))
        def promote(r):
            images=[x for x in r['semantic']['regions'] if x['raw_ordinals']]
            self.assertEqual(len(images),2)
            for x,k in zip(images,(0,3)):
                x.update(kind='figure',caption_options=[k])
        def own(m):
            regs=[n for n in m['nodes'] if n['source_kind']=='region']
            for n,ids in zip(regs,((0,1),(3,4))):
                for b in m['nodes']:
                    if b['source_kind']=='raw' and b['source_index'] in ids:b['parent']=n['id']
        fs=extract_figures(*edit((doc,(p,),conf,e),promote,own))
        self.assertEqual(len(fs),2)
        self.assertTrue(all(f.status=='AMBIGUOUS' and f.reason=='SHARED_GLYPH_SOURCE' for f in fs))


if __name__=='__main__':unittest.main()
