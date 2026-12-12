"""Authored PDF oracle for general processing, not a second extraction engine.

No production code changes. PDF syntax is written without PyMuPDF, and
expectations below are derived from the authored content operators.
"""
import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pymupdf

from core.contracts import Acquisition
from core.ingestion_service import IngestionService
from document.evidence import canonical
from document.native_geometry import bounding_union, center_inside, contains_bbox
from reader.geometry import area, intersection, rotate_bbox
from reader.pdf_reader import PDFReader
from storage.document_repository import SQLiteRepository
from storage.source_storage import LocalSourceStore
from verification.native_primitives.inventory import build, verify, encode, hash_native


def stream(data,extra=b""):
    return b"<< /Length "+str(len(data)).encode()+b" "+extra+b" >>\nstream\n"+data+b"\nendstream"


def authored_pdf():
    # PDF frame: x right, y up. Crop=(10,20,190,280).
    # Unrotated visible frame: (x-10, 280-y); W=180, H=260.
    # Image resource reused at two positions, not two distinct resources.
    objects=[
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        stream(b"FF000000FF000000FFFFFFFF>",b"/Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /ASCIIHexDecode"),
        stream(b"BT /F1 12 Tf 1 0 0 1 30 240 Tm (Alpha) Tj ET\n"
               b"BT /F1 10 Tf 1 0 0 1 35 210 Tm (B2) Tj ET\n"
               b"0.5 w 30 180 m 60 180 l S\n"
               b"q 20 0 0 30 40 120 cm /Im1 Do Q\n"
               b"q 10 0 0 10 100 120 cm /Im1 Do Q"),
        stream(b"")
    ]
    for rotation in (0,90,180,270,0):
        contents=6 if len(objects)==10 else 5
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 300] "
                       b"/CropBox [10 20 190 280] /Resources << /Font << /F1 3 0 R >> "
                       b"/XObject << /Im1 4 0 R >> >> /Rotate "+str(rotation).encode()+
                       b" /Contents "+str(contents).encode()+b" 0 R >>")
    objects[1]=b"<< /Type /Pages /Count 5 /Kids [7 0 R 8 0 R 9 0 R 10 0 R 11 0 R] >>"
    out=bytearray(b"%PDF-1.4\n")
    offsets=[0]
    for i,obj in enumerate(objects,1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode()+obj+b"\nendobj\n")
    xref=len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(out)


class GeneralCompletenessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.path=self.root/"authored.pdf"
        self.data=authored_pdf()
        self.path.write_bytes(self.data)
        self.reader=PDFReader()

    def close_enough(self,actual,expected):
        self.assertEqual(len(actual),len(expected))
        for a,b in zip(actual,expected,strict=True):
            self.assertAlmostEqual(a,b,delta=1e-5)

    def test_G01_pages(self):
        pages=tuple(self.reader.pages(self.path))
        self.assertEqual(self.reader.inspect(self.path).page_count,5)
        self.assertEqual(tuple(p.number for p in pages),(1,2,3,4,5))
        self.assertEqual(tuple(p.geometry.rotation for p in pages),(0,90,180,270,0))
        self.assertEqual(pages[-1].blocks,())
        self.assertEqual(pages[-1].text,"")

    def test_G02_G06_authored_character_and_font_fields(self):
        for p,d in self.reader.pages_with_detail(self.path):
            inv=build(d,[],180,260)
            self.assertTrue(verify(inv,d,[],180,260))
            expected="" if p.number==5 else "AlphaB2"
            self.assertEqual("".join(g.char for g in inv.glyphs),expected)
            if p.number!=5:
                self.close_enough(inv.glyphs[0].origin,(20,40))
                self.close_enough(inv.glyphs[5].origin,(25,70))
                self.assertEqual(tuple((s.font,s.size) for s in inv.spans),(("Helvetica",12.0),("Helvetica",10.0)))
            else:
                self.assertEqual(inv.spans,())

    def test_G03_repeated_image_occurrence_geometry(self):
        expected=[((30,130,50,160),(20,0,0,30,30,130)),
                  ((90,150,100,160),(10,0,0,10,90,150))]
        for p in self.reader.pages(self.path):
            images=[b for b in p.blocks if b.kind=="raster_image"]
            self.assertEqual(len(images),0 if p.number==5 else 2)
            for image,(box,matrix) in zip(sorted(images,key=lambda b:b.bbox),expected):
                self.close_enough(image.bbox,box)
                self.close_enough(image.attributes["transform"],matrix)
                self.assertEqual((image.attributes["width"],image.attributes["height"]),(2,2))

    def test_G04_authored_vector_and_snapshot_fields(self):
        with pymupdf.open(self.path) as doc:
            for p in doc:
                d=PDFReader._detail(p)
                drawings=p.get_drawings()
                inv=build(d,drawings,180,260)
                self.assertTrue(verify(inv,d,drawings,180,260))
                self.assertEqual(len(inv.vectors),0 if p.number==4 else 1)
                if p.number!=4:
                    v=inv.vectors[0]
                    self.close_enough(v.bbox,(20,100,50,100))
                    self.assertEqual(v.kinds,("l",))
                    raw=json.loads(v.source)
                    self.assertEqual(raw["type"],"s")
                    self.assertAlmostEqual(raw["width"],.5,delta=1e-5)
                    self.close_enough(raw["items"][0][1]["values"],(20,100))
                    self.close_enough(raw["items"][0][2]["values"],(50,100))

    def test_G05_G08_coordinate_and_geometry(self):
        box=(10,20,70,100)
        expected={0:(10,20,70,100),90:(160,10,240,70),
                  180:(110,160,170,240),270:(20,110,100,170)}
        for p in self.reader.pages(self.path):
            g=p.geometry
            self.assertEqual(g.mediabox,(0,0,200,300))
            self.assertEqual(g.cropbox,(10,20,190,280))
            w,h=(260,180) if g.rotation in (90,270) else (180,260)
            self.assertEqual(g.rendered_rect,(0,0,w,h))
            rot=rotate_bbox(box,180,260,g.rotation)
            self.assertEqual(rot,expected[g.rotation])
            self.assertEqual(rotate_bbox(rot,w,h,(-g.rotation)%360),box)
            self.assertEqual(area(rot),area(box))
        a,b=(0,0,10,10),(5,5,15,15)
        self.assertEqual(intersection(a,b),(5,5,10,10))
        self.assertEqual(bounding_union([a,b]),(0,0,15,15))
        self.assertTrue(contains_bbox((0,0,15,15),a))
        self.assertTrue(center_inside(a,b))
        self.assertIsNone(intersection(a,(10,0,20,10)))

    def test_G07_G09_G11_source_and_storage_roundtrip(self):
        store=LocalSourceStore(self.root/"sources")
        repo=SQLiteRepository(self.root/"raw.sqlite")
        service=IngestionService(store,repo,self.reader)
        expected=tuple(self.reader.pages(self.path))
        one=service.ingest(self.path)
        two=service.ingest(self.path)
        self.assertNotEqual(one["run_id"],two["run_id"])
        for result in (one,two):
            self.assertEqual(result["status"],"SUCCEEDED")
            self.assertEqual(result["pages"],5)
            self.assertEqual(result["embedded_image_occurrences"],8)
            source=repo.source_for_run(result["run_id"],self.reader.info)
            self.assertEqual(source.sha256,hashlib.sha256(self.data).hexdigest())
            self.assertEqual(store.resolve(source).read_bytes(),self.data)
            self.assertEqual(repo.read_pages(result["run_id"]),expected)
        self.assertEqual(tuple(self.reader.pages(self.path)),expected)
        for p,d in self.reader.pages_with_detail(self.path):
            inv=build(d,[],180,260)
            refs=[g.ref for g in inv.glyphs]
            self.assertEqual(len(refs),len(set(refs)))
            self.assertEqual(hash_native(asdict(inv)),hash_native(asdict(build(d,[],180,260))))
            encoded=canonical(encode(asdict(inv)))
            self.assertEqual(canonical(json.loads(encoded)),encoded)

    def test_G10_G12_integrity_and_fail_closed(self):
        store=LocalSourceStore(self.root/"sources")
        repo=SQLiteRepository(self.root/"raw.sqlite")
        src=store.put(self.path)
        run=repo.start(src,Acquisition("local","authored.pdf"),self.reader.info)
        pages=tuple(self.reader.pages(self.path))
        with self.assertRaises(ValueError):
            repo.complete(run,self.reader.inspect(self.path),pages[:-1])
        with repo.connect() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM pages WHERE run_id=?",(run,)).fetchone()[0],0)
        repo.fail(run,ValueError("incomplete"))
        with self.assertRaises(ValueError):
            repo.read_pages(run)
        stored=store.resolve(src)
        stored.write_bytes(self.data+b"x")
        with self.assertRaises(ValueError):
            store.resolve(src)
        with self.assertRaises(ValueError):
            PDFReader(max_pages=4).inspect(self.path)
        blank=pages[-1]
        self.assertIn("NO_TEXT_LAYER",blank.warnings)
        p,d=next(self.reader.pages_with_detail(self.path))
        inv=build(d,[],180,260)
        with self.assertRaises(ValueError):
            verify(replace(inv,glyphs=inv.glyphs[1:]),d,[],180,260)
        broken=self.root/"broken.pdf"
        broken.write_bytes(b"%PDF-1.4\nnot a PDF")
        badstore=LocalSourceStore(self.root/"bad-sources")
        with self.assertRaises(Exception):
            IngestionService(badstore,repo,self.reader).ingest(broken)
        with repo.connect() as c:
            status,error=c.execute("SELECT status,error FROM runs WHERE origin='broken.pdf'").fetchone()
        self.assertEqual(status,"FAILED")
        self.assertTrue(error)


if __name__=="__main__":
    unittest.main()
