"""Scoped synthetic integration tests; no external semantic adjudication."""
from dataclasses import asdict, replace
import json
import unittest
from unittest.mock import patch

from core.contracts import TextFragment
from document.evidence import canonical, digest
from document.equations import extract_equations
from document.tables import extract_tables
from document.figures import extract_figures
from document.integrated_parser import IntegratedParser
from document.scientific_objects import SourceOwner, _overlaps, extract_scientific_objects
from test_equations import fixture as equation_fixture
from test_tables import fixture as table_fixture
from test_figures import fixture as figure_fixture


def mixed_fixture(raster=False, caption_glyphs=True):
    fixtures = (equation_fixture([((10,20,90,30),'a=b (1)')]),
                table_fixture((), raster=True) if raster else table_fixture(),
                figure_fixture(caption_glyphs=caption_glyphs))
    inputs = []
    for number, (_, pages, _, evidence) in enumerate(fixtures, 1):
        record = json.loads(evidence.pages[0])
        detail = record['detail']
        # Equation glyphs require origins; table/figure-only fixtures omit them.
        for block in detail['blocks']:
            for line in block.get('lines', ()):
                for span in line['spans']:
                    for char in span['chars']:
                        box = char['bbox']
                        char.setdefault('origin', (box[0], box[3]))
        fragments = tuple(TextFragment(tuple(f['source']), tuple(f['bbox']))
                          for f in record['fragments'])
        inputs.append((replace(pages[0], number=number), detail, fragments))
    raw = tuple(p for p, _, _ in inputs)
    parser = IntegratedParser()
    doc, _, evidence = parser.parse('s-mixed','r-mixed',raw,inputs)
    return doc, raw, parser.configuration(), evidence


class ScientificObjectTests(unittest.TestCase):
    def test_mixed_sources_and_repeat(self):
        args = mixed_fixture()
        doc, raw, conf, evidence = args
        before = canonical([asdict(doc), [asdict(p) for p in raw], conf, asdict(evidence)])
        result = extract_scientific_objects(*args)
        self.assertEqual((len(result.equations), len(result.tables), len(result.figures)), (1,1,1))
        self.assertEqual(result.equations, extract_equations(*args))
        self.assertEqual(result.tables, extract_tables(*args))
        self.assertEqual(result.figures, extract_figures(*args))
        self.assertEqual((result.raw_run_id,result.structure_run_id), ('r-mixed','s-mixed'))
        self.assertEqual(result.evidence_manifest_sha256, digest(evidence.manifest))
        self.assertEqual(result.overlaps, ())  # identical local IDs on distinct pages are not shared
        self.assertEqual(result, extract_scientific_objects(*args))
        self.assertEqual(before, canonical([asdict(doc), [asdict(p) for p in raw], conf, asdict(evidence)]))

    def test_unsupported_states_preserved(self):
        result = extract_scientific_objects(*mixed_fixture(raster=True, caption_glyphs=False))
        self.assertEqual(result.tables[0].status, 'NEEDS_OCR')
        self.assertEqual(result.figures[0].status, 'INCOMPLETE')
        self.assertEqual(result.figures[0].axes, 'NOT_EVALUATED')

    def test_cross_kind_reference_index(self):
        # Deliberately collide output references to test index logic independently
        # of classifier behavior; this is not a claim about a real page.
        e, = extract_equations(*equation_fixture([((10,20,90,30),'a=b (1)')]))
        t, = extract_tables(*table_fixture())
        f, = extract_figures(*figure_fixture())
        ref = (0,0,0,0)
        f = replace(f, captions=(replace(f.captions[0], glyph_refs=(ref,ref)),))
        overlaps = _overlaps((e,), (t,), (f,))
        shared = {(o.reference_kind,o.reference):o.owners for o in overlaps}
        expected = (SourceOwner('equation',0),SourceOwner('figure',0),SourceOwner('table',0))
        self.assertEqual(shared['native_glyph',ref], expected)
        self.assertEqual(shared['raw_block',(0,)], expected)
        self.assertEqual(overlaps, _overlaps((e,), (t,), (f,)))
        self.assertTrue(all(o.page == 1 for o in overlaps))

    def test_possible_references_not_claimed(self):
        e, = extract_equations(*equation_fixture([((10,20,90,30),'a=b (1)')]))
        t, = extract_tables(*table_fixture())
        f, = extract_figures(*figure_fixture())
        t = replace(t, raw_ordinals=(), caption_options=(), cells=(),
                    unassigned_glyph_refs=(e.parts[0].glyphs[0].ref,))
        f = replace(f, image_ordinals=(), figure_text=(),
                    captions=(replace(f.captions[0],raw_ordinal=99,glyph_refs=(),
                                      continuation_options=(0,)),))
        self.assertEqual(_overlaps((e,), (t,), (f,)), ())

    def test_duplicate_page_rejected(self):
        doc, raw, conf, evidence = mixed_fixture()
        with self.assertRaisesRegex(ValueError,'Duplicate source page'):
            extract_scientific_objects(doc,(raw[0],raw[0]),conf,evidence)

    def test_tampered_manifest_rejected(self):
        doc, raw, conf, evidence = mixed_fixture()
        with self.assertRaises(ValueError):
            extract_scientific_objects(doc,raw,conf,replace(evidence,pages=(evidence.pages[0]+' ',*evidence.pages[1:])))

    def test_no_partial_result_when_extractor_fails(self):
        args = mixed_fixture()
        with patch('document.scientific_objects._extract_tables',side_effect=ValueError('broken table evidence')):
            with self.assertRaisesRegex(ValueError,'broken table evidence'):
                extract_scientific_objects(*args)


    def test_same_page_equation_inside_figure(self):
        # Independent authored geometry and native text; use the actual parser
        # and all three extractors, without substituting output objects.
        marker = 'a=b (1)'
        _, pages, _, evidence = figure_fixture(marker=marker)
        detail = json.loads(evidence.pages[0])['detail']
        for block in detail['blocks']:
            for line in block['lines']:
                for span in line['spans']:
                    for char in span['chars']:
                        char['origin'] = (char['bbox'][0], char['bbox'][3])
        parser = IntegratedParser()
        doc, _, evidence = parser.parse('s','r',pages,((pages[0],detail,()),))
        result = extract_scientific_objects(doc,pages,parser.configuration(),evidence)
        self.assertEqual((len(result.equations),len(result.tables),len(result.figures)),(1,0,1))
        owners = (SourceOwner('equation',0),SourceOwner('figure',0))
        self.assertEqual([(o.page,o.reference_kind,o.reference,o.owners) for o in result.overlaps],
                         [(1,'native_glyph',(1,0,0,i),owners) for i in range(len(marker))])
        self.assertEqual(result.equations[0].status,'PROVISIONAL')
        self.assertEqual(result.figures[0].status,'PROVISIONAL')

    def test_same_kind_only_is_not_cross_kind_overlap(self):
        e, = extract_equations(*equation_fixture([((10,20,90,30),'a=b (1)')]))
        self.assertEqual(_overlaps((e,e),(),()),())
