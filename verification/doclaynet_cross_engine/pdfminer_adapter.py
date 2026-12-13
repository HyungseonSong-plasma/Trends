"""Alternative parser boundary. Not imported by the product runtime."""
import io
import re
from collections import Counter

from verification.doclaynet_characters.runner import compact


def extract(pdf_bytes):
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTChar, LTContainer, LAParams

    pages=list(extract_pages(io.BytesIO(pdf_bytes),laparams=LAParams(all_texts=True)))
    if len(pages)!=1:
        return {"status":"UNSUPPORTED_PAGE_COUNT","page_count":len(pages)},[]
    page=pages[0]
    glyphs=[]
    unresolved=0

    def walk(node):
        nonlocal unresolved
        if isinstance(node,LTChar):
            text=node.get_text()
            if re.fullmatch(r"\(cid:\d+\)",text):
                unresolved+=1
                return
            text=compact(text)
            if text:
                glyphs.append((Counter(text),list(node.bbox)))
        elif isinstance(node,LTContainer):
            for child in node:
                walk(child)

    walk(page)
    return {"status":"TEXT_AVAILABLE" if glyphs else "NO_TEXT",
            "page_bbox":list(page.bbox),"glyph_count":len(glyphs),
            "unresolved_cid_glyphs":unresolved},glyphs
