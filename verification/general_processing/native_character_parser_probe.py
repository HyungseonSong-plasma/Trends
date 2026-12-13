"""Audit-only low-level native parser transport probe. Not an approved parser."""
import hashlib
import json
import pymupdf
from pypdf.generic import ContentStream,DecodedStreamObject,ArrayObject,TextStringObject,ByteStringObject
from .source_character_inventory import string_bytes

m=pymupdf.mupdf


def normalize(data,page_number=1,*,raw=False):
    """Normalized native serialization; never call this original source bytes."""
    with pymupdf.open(stream=data,filetype="pdf") as doc:
        pdf=m.pdf_document_from_fz_document(doc.this)
        obj=m.pdf_lookup_page_obj(pdf,page_number-1)
        resources=m.pdf_dict_gets(obj,"Resources")
        contents=m.pdf_dict_gets(obj,"Contents")
        buf=m.FzBuffer(1024)
        proc=m.pdf_new_buffer_processor(buf,1,1)
        cookie=m.FzCookie()
        if raw:
            m.pdf_process_raw_contents(proc,pdf,contents,cookie)
        else:
            m.pdf_process_contents(proc,pdf,resources,contents,cookie)
        m.pdf_close_processor(proc)
        result=m.fz_buffer_extract_copy(buf)
        return {"source_sha256":hashlib.sha256(data).hexdigest(),
                "normalized_bytes":result,"errors":cookie.errors(),
                "incomplete":cookie.incomplete(),
                "status":"OBSERVED" if not cookie.errors() and not cookie.incomplete() else "REJECTED"}


def show_strings(data):
    """Independent comparator for trusted bytes only, not a product dependency."""
    stream=DecodedStreamObject()
    stream.set_data(data)
    rows=[]
    for operands,op in ContentStream(stream,None).operations:
        if op==b"TJ":
            rows.append((op,tuple((i,string_bytes(v)) for i,v in enumerate(operands[0])
                                  if isinstance(v,(TextStringObject,ByteStringObject)))))
        elif op in (b"Tj",b"'",b'"'):
            pos=2 if op==b'"' else 0
            rows.append((op,((pos,string_bytes(operands[pos])),)))
    return rows


def callback_nul_probe(data):
    """Test SWIG callback transport only on ASCII with an embedded NUL."""
    class Probe(m.PdfProcessor2):
        def __init__(self):
            super().__init__()
            self.rows=[]
            self.use_virtual_op_Tj()

        def op_Tj(self,ctx,value,length):
            self.rows.append({"type":type(value).__name__,"value":value,"length":length})

    with pymupdf.open(stream=data,filetype="pdf") as doc:
        pdf=m.pdf_document_from_fz_document(doc.this)
        page=m.pdf_lookup_page_obj(pdf,0)
        res=m.pdf_dict_gets(page,"Resources")
        contents=m.pdf_dict_gets(page,"Contents")
        proc=Probe()
        cookie=m.FzCookie()
        m.pdf_process_contents(proc,pdf,res,contents,cookie)
        m.pdf_close_processor(proc)
        return {"rows":proc.rows,"errors":cookie.errors(),"incomplete":cookie.incomplete()}
