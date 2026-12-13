"""Render a locally supplied exact source PDF for review; never upload the image."""
import argparse
import json
from pathlib import Path

from verification.doclaynet_reference.runner import digest
from verification.doclaynet_audit.runner import require


def render(page,pdf,output,*,rights_acknowledged=False):
    import pymupdf
    require(rights_acknowledged,"Local source-use rights acknowledgement required")
    raw=pdf.read_bytes()
    require(digest(raw)==page["source"]["pdf_sha256"],"PDF identity mismatch")
    with pymupdf.open(stream=raw,filetype="pdf") as doc:
        require(len(doc)==1 and doc[0].rotation==0,"Unsupported PDF geometry")
        p=doc[0]
        require(max(map(abs,p.cropbox_position))<1e-6,"Unsupported crop origin")
        require(max(abs(a-b) for a,b in zip([p.rect.width,p.rect.height],page["pdf_points"],strict=True))<1e-6,"PDF frame mismatch")
        output.mkdir(parents=True,exist_ok=False)
        p.get_pixmap(matrix=pymupdf.Matrix(2,2),alpha=False).save(output/"01-original.png")
        for r in page["formula_regions"]:
            x0,y0,x1,y1=r["bbox_1000"]
            rect=pymupdf.Rect(x0*p.rect.width/1000,y0*p.rect.height/1000,x1*p.rect.width/1000,y1*p.rect.height/1000)
            p.draw_rect(rect,color=(1,0,0),width=0.7,overlay=True)
        p.get_pixmap(matrix=pymupdf.Matrix(2,2),alpha=False).save(output/"02-source-annotation-overlay.png")
    # Deliberately no document save or upload.


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("packet",type=Path)
    p.add_argument("page_id")
    p.add_argument("pdf",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--acknowledge-local-source-rights",action="store_true")
    a=p.parse_args()
    packet=json.loads(a.packet.read_text())
    pages=[r for r in packet["pages"] if r["page_id"]==a.page_id]
    require(len(pages)==1,"Page ID not unique")
    render(pages[0],a.pdf,a.output,rights_acknowledged=a.acknowledge_local_source_rights)


if __name__=="__main__":
    main()
