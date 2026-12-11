import json
import unittest
from dataclasses import replace, asdict
from document.evidence import Evidence, canonical, digest
from document.validation import validate_structure
from document.scientific_objects import extract_scientific_objects
from test_tables import fixture as table_fixture
from test_equations import fixture as equation_fixture
from test_scientific_objects import mixed_fixture

class SourceIntegrityTests(unittest.TestCase):
    def changed(self,args,record_edit=None,manifest_edit=None):
        doc,pages,conf,e=args
        m=json.loads(e.manifest);r=json.loads(e.pages[0])
        if record_edit: record_edit(r)
        if manifest_edit: manifest_edit(m)
        records=(canonical(r),*e.pages[1:]);m['page_sha256']=[digest(x) for x in records]
        return doc,pages,conf,Evidence(canonical(m),records)
    def verify(self,args):
        doc,pages,conf,e=args
        e.verify(doc,pages,conf)
    def change_ref(self,r,ref):
        old=r['fragments'][0]['source'];r['fragments'][0]['source']=ref
        for region in r['semantic']['regions']:
            if region['grid']:
                region['grid']['rows']=[[ref if x==old else x for x in row] for row in region['grid']['rows']]
    def test_valid_mixed_unchanged(self):
        args=mixed_fixture();before=canonical(asdict(args[-1]))
        self.verify(args);self.assertEqual(len(extract_scientific_objects(*args).tables),1)
        self.assertEqual(before,canonical(asdict(args[-1])))
    def test_invalid_fragment_block(self):
        args=self.changed(table_fixture(),lambda r:self.change_ref(r,[999,0,0]))
        with self.assertRaisesRegex(ValueError,'fragment reference'):self.verify(args)
    def test_invalid_fragment_line(self):
        args=self.changed(table_fixture(),lambda r:self.change_ref(r,[0,999,0]))
        with self.assertRaisesRegex(ValueError,'fragment reference'):self.verify(args)
    def test_invalid_fragment_type(self):
        for ref in ([False,0,0],[0,-1,0],[0,0,0.0]):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                self.verify(self.changed(table_fixture(),lambda r:self.change_ref(r,ref)))
    def test_sparse_fragment_ordinal(self):
        with self.assertRaisesRegex(ValueError,'fragment ordinal'):
            self.verify(self.changed(table_fixture(),lambda r:self.change_ref(r,[0,0,99])))
    def test_missing_parent(self):
        args=equation_fixture([((10,20,90,30),'a=b (1)')])
        with self.assertRaisesRegex(ValueError,'node parent'):
            self.verify(self.changed(args,manifest_edit=lambda m:m['nodes'][0].update(parent='missing')))
    def test_contradictory_kind(self):
        args=equation_fixture([((10,20,90,30),'a=b (1)')])
        with self.assertRaisesRegex(ValueError,'node kind'):
            self.verify(self.changed(args,manifest_edit=lambda m:m['nodes'][0].update(kind='paragraph')))
    def test_wrong_node_ordinal(self):
        args=equation_fixture([((10,20,90,30),'a=b (1)')])
        with self.assertRaisesRegex(ValueError,'node ordinal'):
            self.verify(self.changed(args,manifest_edit=lambda m:m['nodes'][0].update(ordinal=9)))
    def test_false_omission(self):
        args=equation_fixture([((10,20,90,30),'a=b (1)')])
        doc,pages,conf,e=args;m=json.loads(e.manifest)
        doc=replace(doc,objects=());m['projection_sha256']=digest(canonical(asdict(doc)))
        m['projection_omissions']=[m['nodes'][0]['id']]
        with self.assertRaisesRegex(ValueError,'node projection'):
            self.verify((doc,pages,conf,replace(e,manifest=canonical(m))))
    def test_duplicate_page_validation(self):
        doc,pages,conf,e=equation_fixture([((10,20,90,30),'a=b (1)')])
        self.assertIn('PAGE_IDENTITY',[i.code for i in validate_structure(doc,pages*2)])
        m=json.loads(e.manifest);m['page_sha256']*=2
        with self.assertRaisesRegex(ValueError,'source page identity'):
            self.verify((doc,pages*2,conf,Evidence(canonical(m),e.pages*2)))
    def test_invalid_raw_ordinal(self):
        doc,pages,conf,e=equation_fixture([((10,20,90,30),'a=b (1)')])
        p=replace(pages[0],blocks=pages[0].blocks*2)
        self.assertIn('RAW_IDENTITY',[i.code for i in validate_structure(doc,(p,))])
    def test_invalid_continuation(self):
        args=equation_fixture([((10,20,90,30),'a=b (1)')])
        with self.assertRaisesRegex(ValueError,'continuation reference'):
            self.verify(self.changed(args,manifest_edit=lambda m:m['continuations'].append({'page':1,'blocks':[0,999],'kind':'equation','reason':'test'})))
