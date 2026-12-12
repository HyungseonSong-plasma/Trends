"""Independent source-code/paint reference controls for product correspondence."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from reader.native_character_correspondence import capture_correspondence,verify,match_ordered
from reader.pdf_reader import PDFReader
from core.character_observation_service import CharacterObservationService
from core.ingestion_service import IngestionService
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from .character_occurrence_audit import CASES,fixture
from .test_declared_character_mapping import cmap,composite
from .test_character_stream_inventory import fixture as stream_fixture,form
from .text_font_audit import stream


def refs(link):
    return [r for channel in link["paint_channels"] for r in channel["trace_refs"]]


def row(i,cp,mode=0):
    return {"source_ref":[0,i],"source_code_hex":f"{i:02X}","unicode_codepoints":cp,"render_mode":mode}


class ProductCorrespondenceTests(unittest.TestCase):
    def test_multicodepoint_ordered_channels(self):
        rows=[row(0,[65],2),row(1,[102,105],2),row(2,[120572],0)]
        tokens=[(0,0,65,1),(0,1,102,1),(0,2,105,1),
                (1,0,65,0),(1,1,102,0),(1,2,105,0),(2,0,120572,0)]
        links,reason=match_ordered(rows,tokens)
        self.assertIsNone(reason)
        self.assertEqual([refs(x) for x in links],
                         [[[1,0],[0,0]],[[1,1],[1,2],[0,1],[0,2]],[[2,0]]])
        self.assertEqual([x["source_ref"] for x in links],[[0,0],[0,1],[0,2]])
        for bad in (tokens[:-1],tokens+[tokens[-1]],tokens[::-1],
                    tokens[:-1]+[(2,0,66,0)]):
            self.assertIsNone(match_ordered(rows,bad)[0])
        self.assertIsNone(match_ordered([row(0,[0xfffd])],[(0,0,0xfffd,0)])[0])
        self.assertIsNone(match_ordered([row(0,[65],7)],[])[0])
        self.assertIsNone(match_ordered([row(0,[65]),row(0,[65])],
                                         [(0,0,65,0),(0,1,65,0)])[0])

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_prior_authored_cases(self):
        for name,content,_,expected,crop,unknown in CASES:
            if unknown:
                continue
            with self.subTest(name=name):
                data=fixture(content,crop,unknown)
                r=capture_correspondence(data,1)
                self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
                self.assertEqual([x["unicode_codepoints"] for x in r["links"]],[[ord(c)] for c in expected])
                self.assertEqual([refs(x) for x in r["links"]],
                    [[[x["span_index"],x["char_index"]]] for x in r["observation"]["trace_refs"]])
                self.assertEqual(r["unmatched_trace_refs"],[])
                self.assertEqual(r["rawdict_correspondence"],"NOT_EVALUATED")
                self.assertEqual(r["original_operator_identity"],"NOT_EVALUATED")

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_overprint_and_fill_stroke_are_distinct(self):
        data=fixture(CASES[1][1],False,False)
        r=capture_correspondence(data,1)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual([x["source_ref"] for x in r["links"]],[[0,0],[1,0]])
        self.assertEqual([refs(x) for x in r["links"]],[[[0,0]],[[1,0]]])
        data=fixture(b"BT /F1 12 Tf 2 Tr 1 0 0 1 30 240 Tm (AB) Tj 0 Tr 1 0 0 1 30 210 Tm (C) Tj ET",False,False)
        r=capture_correspondence(data,1)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual([x["source_ref"] for x in r["links"]],[[0,0],[0,1],[1,0]])
        self.assertEqual([refs(x) for x in r["links"]],[[[0,0],[1,0]],[[0,1],[1,1]],[[2,0]]])

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_composite_ligature_expansion(self):
        data=composite(cmap(2,b"3 beginbfchar\n<0001> <03B1>\n<0002> <00660069>\n<0003> <D835DEFC>\nendbfchar"))
        r=capture_correspondence(data,1)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual([x["source_ref"] for x in r["links"]],[[0,0],[0,2],[0,4]])
        self.assertEqual([x["unicode_codepoints"] for x in r["links"]],[[945],[102,105],[120572]])
        self.assertEqual([len(refs(x)) for x in r["links"]],[1,2,1])
        self.assertEqual([v for x in r["links"] for v in refs(x)],
                         [[v["span_index"],v["char_index"]] for v in r["observation"]["trace_refs"]])
        self.assertTrue(verify(r,data,1))

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_nested_form_reference_resolution(self):
        data=stream_fixture(b"5 0 R",[
            stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (A) Tj ET /Outer Do /Outer Do"),
            form(b"BT /F1 12 Tf 1 0 0 1 30 180 Tm (B) Tj ET /Inner Do",
                 b"/Resources << /Font << /F1 3 0 R >> /XObject << /Inner 7 0 R >> >>"),
            form(b"BT /F1 12 Tf 1 0 0 1 30 120 Tm (C) Tj ET",
                 b"/Resources << /Font << /F1 3 0 R >> >>")],
            b"/Font << /F1 3 0 R >> /XObject << /Outer 6 0 R >>")
        r=capture_correspondence(data,1)
        self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
        self.assertEqual([x["unicode_codepoints"] for x in r["links"]],[[65],[66],[67],[66],[67]])
        rows=r["mapping"]["transport"]["rows"]
        paths=[rows[x["source_ref"][0]]["path"] for x in r["links"]]
        self.assertEqual([len(p) for p in paths],[0,1,2,1,2])
        self.assertNotEqual(paths[2],paths[4])

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_unsupported_unknown_and_empty(self):
        data=fixture(CASES[-1][1],False,True)
        r=capture_correspondence(data,1)
        self.assertEqual(r["status"],"UNSUPPORTED",r["reason"])
        self.assertEqual(r["links"],[])
        self.assertEqual(r["unresolved_operand_refs"],[0])
        self.assertEqual(len(r["unmatched_trace_refs"]),1)
        data=composite(cmap(2,b"1 beginbfchar\n<0001> <0041>\nendbfchar"))
        r=capture_correspondence(data,1)
        self.assertEqual(r["status"],"UNKNOWN",r["reason"])
        self.assertEqual(r["links"],[])
        self.assertEqual(r["unmatched_source_refs"],[[0,0],[0,2],[0,4]])
        data=fixture(b"BT /F1 12 Tf ET",False,False)
        r=capture_correspondence(data,1)
        self.assertEqual(r["status"],"NOT_APPLICABLE",r["reason"])
        self.assertEqual(r["links"],[])

    @unittest.skipUnless(sys.platform=="linux","Linux worker required")
    def test_service_replay_tamper(self):
        data=fixture(CASES[1][1],False,False)
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/"input.pdf"
            p.write_bytes(data)
            store=LocalSourceStore(root/"sources")
            repo=SQLiteRepository(root/"db.sqlite")
            run=IngestionService(store,repo,PDFReader()).ingest(p)["run_id"]
            before=repo.read_pages(run)
            svc=CharacterObservationService(store,repo)
            r=svc.read_correspondence(run,1)
            self.assertEqual(r["status"],"CONDITIONAL_MATCH",r["reason"])
            self.assertTrue(verify(r,data,1))
            bad=deepcopy(r)
            bad["links"][0]["paint_channels"][0]["trace_refs"]=[[0,999]]
            with self.assertRaises(ValueError):
                verify(bad,data,1)
            self.assertEqual(repo.read_pages(run),before)
            source=repo.source_for_run(run,PDFReader.info)
            store.resolve(source).write_bytes(data+b"tampered")
            with self.assertRaises(ValueError):
                svc.read_correspondence(run,1)


if __name__=="__main__":
    unittest.main()
