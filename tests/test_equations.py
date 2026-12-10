import unittest
import json
from dataclasses import replace
from core.contracts import Page, PageGeometry, RawBlock
from document.evidence import Evidence, canonical, digest
from document.equations import extract_equations
from document.integrated_parser import IntegratedParser


def fixture(items, chars=None):
    g = PageGeometry(0,(0,0,200,200),(0,0,200,200),(0,0,200,200))
    blocks=tuple(RawBlock(i,'text',box,t) for i,(box,t) in enumerate(items))
    p=Page(1,'\n'.join(b.text for b in blocks),g,blocks)
    lines=[]
    for i,b in enumerate(blocks):
        text=b.text if chars is None else chars[i]
        width=(b.bbox[2]-b.bbox[0])/max(len(text),1)
        lines.append({'spans':[{'chars':[{'c':c,'bbox':(b.bbox[0]+j*width,b.bbox[1],b.bbox[0]+(j+1)*width,b.bbox[3]),'origin':(b.bbox[0]+j*width,b.bbox[3]-1)} for j,c in enumerate(text)]}]})
    d={'blocks':[{'lines':lines}]}
    parser=IntegratedParser();doc,_,e=parser.parse('s','r',(p,),((p,d,()),))
    return doc,(p,),parser.configuration(),e


def edit(args, *, labels=None, relations=None):
    doc,pages,conf,e=args
    m=json.loads(e.manifest);r=json.loads(e.pages[0])
    if labels is not None:
        for b in r['semantic']['blocks']:b['kind']=labels.get(b['ordinal'],b['kind'])
    if relations is not None:m['continuations']=relations
    page=canonical(r);m['page_sha256']=[digest(page)]
    return doc,pages,conf,Evidence(canonical(m),(page,))


def relation(a,b):
    return {'page':1,'blocks':[a,b],'kind':'equation','reason':'same_row_math_and_number'}


class EquationTests(unittest.TestCase):
    def test_exact_native_glyphs(self):
        args=fixture([((10,20,90,30),'x² =  α (1a)\n')])
        e,=extract_equations(*args)
        self.assertEqual((e.label,e.status,e.version),('1a','PROVISIONAL','0.1.0'))
        self.assertEqual(e.parts[0].raw_text,'x² =  α (1a)\n')
        self.assertEqual(''.join(g.text for g in e.parts[0].glyphs),'x² =  α (1a)\n')
        self.assertEqual(e.parts[0].glyphs[2].ref,(0,0,0,2))
        self.assertEqual((e.raw_run_id,e.structure_run_id),('r','s'))
        self.assertEqual(e.record_sha256,digest(args[-1].pages[0]))

    def test_split_number(self):
        args=edit(fixture([((10,20,80,30),'a=b'),((100,20,130,30),'(2)')]),relations=[relation(0,1)])
        e,=extract_equations(*args)
        self.assertEqual((e.label,e.status,e.reason),('2','PROVISIONAL','equation_continuation'))
        self.assertEqual(tuple(p.raw_ordinal for p in e.parts),(0,1))
        self.assertEqual(e.bbox,(10,20,130,30))

    def test_mismatch_and_empty(self):
        for text,expected in [('x=b (1)','MISMATCH'),('','NO_GLYPHS')]:
            args=fixture([((10,20,90,30),'a=b (1)')],[text])
            e,=extract_equations(*args)
            self.assertEqual((e.status,e.parts[0].mapping),('INCOMPLETE',expected))

    def test_unique_pair_supersedes_seed(self):
        args=edit(fixture([((10,20,80,30),'a=b (1)'),((100,20,130,30),'(2)')]),relations=[relation(0,1)])
        e,=extract_equations(*args)
        self.assertIsNone(e.label);self.assertEqual(e.status,'AMBIGUOUS')

    def test_competing_pairs(self):
        args=edit(fixture([((10,20,80,30),'a=b'),((100,20,130,30),'(2)'),((140,20,170,30),'(3)')]),relations=[relation(0,1),relation(0,2)])
        eq=extract_equations(*args)
        self.assertEqual(len(eq),2);self.assertTrue(all(e.status=='AMBIGUOUS' for e in eq))

    def test_overlapping_glyph_source(self):
        args=edit(fixture([((10,20,80,30),'a=b (1)'),((10,20,80,30),'a=b (2)')]),labels={0:'equation',1:'equation'})
        eq=extract_equations(*args)
        self.assertEqual(len(eq),2);self.assertTrue(all(e.status=='AMBIGUOUS' for e in eq))

    def test_invalid_continuation(self):
        args=edit(fixture([((10,20,90,30),'a=b (1)')]),relations=[relation(0,99)])
        with self.assertRaisesRegex(ValueError,'continuation reference'):extract_equations(*args)

    def test_hash_rejection(self):
        doc,pages,conf,e=fixture([((10,20,90,30),'a=b (1)')])
        with self.assertRaisesRegex(ValueError,'manifest mismatch'):extract_equations(doc,pages,conf,replace(e,pages=(e.pages[0]+' ',)))
        with self.assertRaisesRegex(ValueError,'raw snapshot mismatch'):extract_equations(doc,(replace(pages[0],text='other'),),conf,e)

    def test_no_candidate(self):
        self.assertEqual(extract_equations(*fixture([((10,20,90,30),'Plain text.')])) ,())
