"""Logical document contracts; independent of PDF engines and storage."""
from dataclasses import dataclass
from enum import StrEnum

DOCUMENT_CONTRACT_VERSION = '1.0'

class ObjectType(StrEnum):
    TITLE = 'title'
    FRONT_MATTER = 'front_matter'
    ABSTRACT = 'abstract'
    SECTION = 'section'
    PARAGRAPH = 'paragraph'
    EQUATION = 'equation'
    TABLE = 'table'
    FIGURE = 'figure'
    CAPTION = 'caption'
    REFERENCE = 'reference'
    FOOTNOTE = 'footnote'
    UNKNOWN = 'unknown'

@dataclass(frozen=True)
class SourceLocation:
    """One-based page; same unrotated point coordinates as RawBlock.
    Ordinals are local to this page and the document's raw_run_id.
    A region may have no corresponding RawBlock (e.g. vector graphics).
    """
    page: int
    bbox: tuple[float, float, float, float]
    block_ordinals: tuple[int, ...] = ()

@dataclass(frozen=True)
class DocumentObject:
    """IDs are local to a structure run. Ordinal is zero-based among siblings.
    None parent means a child of the implicit document root.
    Text is derived; original text remains in the raw run.
    """
    object_id: str
    kind: ObjectType
    parent_id: str | None
    ordinal: int
    label: str | None
    text: str | None
    locations: tuple[SourceLocation, ...]

@dataclass(frozen=True)
class StructuredDocument:
    structure_run_id: str
    raw_run_id: str
    contract_version: str
    objects: tuple[DocumentObject, ...]
