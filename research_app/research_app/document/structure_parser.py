"""Conservative first parser over raw blocks; no PDF or database imports."""
import re
from collections import Counter
from typing import Iterable
from ..core.contracts import Page
from .contracts import DOCUMENT_CONTRACT_VERSION, DocumentObject, ObjectType, SourceLocation, StructuredDocument
from .validation import ValidationIssue

# The first parser recognizes common journal-style headings, not all layouts.
_SECTION = re.compile(r'^([IVXLCDM]+)\.\s+([A-Z][A-Z\s–—-]+)$')
_SUBSECTION = re.compile(r'^([A-Z])\.\s*\n\s*([A-Z][^\n]*(?:\n[^\n]+)?)$')
_SUBSUBSECTION = re.compile(r'^(\d{1,2})\.\s*\n\s*([A-Z][^\n]*(?:\n[^\n]+)?)$')
_CAPTION = re.compile(r'^(FIG(?:URE)?\.?\s+\d+[A-Za-z]?|TABLE\s+(?:[IVXLCDM]+|\d+))\.',re.I)
_EQ_END = re.compile(r'\((\d{1,3}[*∗]?)\)\s*$')
_SPECIAL = {'ACKNOWLEDGMENTS','AUTHOR DECLARATIONS','DATA AVAILABILITY','REFERENCES','APPENDIX','SUPPLEMENTARY MATERIAL'}
_PROSE = {ObjectType.TITLE,ObjectType.FRONT_MATTER,ObjectType.ABSTRACT,ObjectType.SECTION,ObjectType.PARAGRAPH,ObjectType.CAPTION,ObjectType.REFERENCE,ObjectType.FOOTNOTE}


def normalize_text(text: str | None, kind: ObjectType) -> str | None:
    """Only join ordinary alphabetic word breaks in prose; no dehyphenation,
    Unicode folding, scientific-symbol substitution, or equation editing.
    """
    if text is None or kind not in _PROSE: return text
    return re.sub(r'(?<=[A-Za-z])\n(?=[A-Za-z])',' ',text).strip()


class StructureParser:
    name='StructureParser'
    version='0.1.0'
    def configuration(self) -> dict:
        return {'order':'native-block-order','normalization':'conservative-prose-v1',
                'segmentation':'one-object-per-raw-block','layout_profile':'journal-heading-heuristic-v1'}

    def parse(self, structure_run_id: str, raw_run_id: str, pages: Iterable[Page]) -> tuple[StructuredDocument, tuple[ValidationIssue,...]]:
        objects=[]; issues=[]; counts=Counter(); stack={}
        def add(kind, parent, label, text, page, block):
            oid=f'o{len(objects)+1:06d}'
            obj=DocumentObject(oid,kind,parent,counts[parent],label,normalize_text(text,kind),
                               (SourceLocation(page.number,block.bbox,(block.ordinal,)),))
            objects.append(obj); counts[parent]+=1
            return oid
        def warn(code, message, oid=None): issues.append(ValidationIssue(code,'WARNING',message,oid))
        warn('READING_ORDER_UNVERIFIED','Native raw block order is a provisional sequence, not verified reading order.')
        warn('SEGMENTATION_INCOMPLETE','Paragraphs and equations can span blocks/pages; no general merging or splitting is performed.')
        warn('REGIONS_UNVERIFIED','Caption detection does not establish full figure or table bounds; vector regions are not inferred.')
        for page in pages:
            # Only recognize an unlabelled front matter/abstract for a narrow,
            # recognizable arXiv-style first-page pattern, not fixed page offsets alone.
            texts=[b for b in page.blocks if b.kind=='text']
            front={}
            if page.number==1 and len(texts)>=5 and _SECTION.fullmatch((texts[4].text or '').strip()) and re.match(r'^\(Dated:',(texts[2].text or '').strip()) and len((texts[3].text or '').split())>=30:
                front={texts[0].ordinal:ObjectType.TITLE,texts[1].ordinal:ObjectType.FRONT_MATTER,texts[2].ordinal:ObjectType.FRONT_MATTER,texts[3].ordinal:ObjectType.ABSTRACT}
            for block in page.blocks:
                raw=block.text; t=(raw or '').strip(); label=None; level=None
                kind=ObjectType.UNKNOWN
                if block.kind=='text':
                    if block.ordinal in front: kind=front[block.ordinal]
                    elif (m:=_SECTION.fullmatch(t)) and len(t)<180: kind=ObjectType.SECTION; level=1; label=m[1]
                    elif t in _SPECIAL: kind=ObjectType.SECTION; level=1
                    elif 1 in stack and (m:=_SUBSECTION.fullmatch(t)) and len(t)<140: kind=ObjectType.SECTION; level=2; label=m[1]
                    elif 2 in stack and (m:=_SUBSUBSECTION.fullmatch(t)) and len(t)<140: kind=ObjectType.SECTION; level=3; label=m[1]
                    elif (m:=_CAPTION.match(t)): kind=ObjectType.CAPTION; label=m[1]
                    elif t.startswith('Abstract\n') or t.startswith('Abstract:'): kind=ObjectType.ABSTRACT
                    elif re.match(r'^a\)Corresponding author:',t,re.I): kind=ObjectType.FOOTNOTE
                    elif (m:=_EQ_END.search(t)) and len(t)<400 and any(s in t for s in ('=','∑','∫','−','+','/')):
                        kind=ObjectType.EQUATION; label=f'({m[1]})'
                    elif len(t.split())>=18 and re.search(r'[A-Za-z]{3,}',t) and re.search(r'[.!?](?:\s|$)',t): kind=ObjectType.PARAGRAPH
                if level is not None:
                    for k in list(stack):
                        if k>=level: del stack[k]
                    parent=stack[max(stack)] if stack else None
                elif kind in (ObjectType.TITLE,ObjectType.FRONT_MATTER,ObjectType.ABSTRACT): parent=None
                else: parent=stack[max(stack)] if stack else None
                oid=add(kind,parent,label,raw,page,block)
                if level is not None: stack[level]=oid
                if kind is ObjectType.EQUATION: warn('EQUATION_FRAGMENT','Numbered equation candidate; full formula boundary is not verified.',oid)
        return StructuredDocument(structure_run_id,raw_run_id,DOCUMENT_CONTRACT_VERSION,tuple(objects)),tuple(issues)
