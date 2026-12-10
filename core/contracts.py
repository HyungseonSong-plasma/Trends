"""Versioned raw-document data and interface contracts (stdlib only)."""
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Protocol, TypedDict

CONTRACT_VERSION = '1.1'


@dataclass(frozen=True)
class Source:
    sha256: str
    size: int
    key: str


@dataclass(frozen=True)
class Acquisition:
    kind: str
    origin: str
    final_url: str | None = None


@dataclass(frozen=True)
class RawBlock:
    """Zero-based extraction ordinal, not semantic reading order.

    bbox=(x0,y0,x1,y1) in unrotated page coordinates, top-left origin,
    x right, y down, PDF points (1/72 inch), relative to the unrotated
    visible page origin. Text blocks precede raster-image occurrences.
    """
    ordinal: int
    kind: str
    bbox: tuple[float, float, float, float]
    text: str | None = None
    attributes: dict[str, Any] | None = None


@dataclass(frozen=True)
class PageGeometry:
    """Rotation in clockwise degrees; boxes are in PDF points.

    mediabox: native PDF media box (PDF coordinate convention).
    cropbox: unrotated crop box in top-left-oriented media coordinates.
    rendered_rect: visible page bounds after rotation, origin (0,0).
    These boxes use different frames; they are not RawBlock bboxes.
    """
    rotation: int
    mediabox: tuple[float, float, float, float]
    cropbox: tuple[float, float, float, float]
    rendered_rect: tuple[float, float, float, float]


@dataclass(frozen=True)
class Page:
    """One-based page number; native text order, not semantic order."""
    number: int
    text: str
    geometry: PageGeometry
    blocks: tuple[RawBlock, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Document:
    page_count: int
    metadata: dict[str, Any]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReaderInfo:
    name: str
    version: str
    engine: str
    engine_version: str


class ExtractionResult(TypedDict):
    run_id: str
    status: str
    pages: int
    pages_with_text: int
    text_characters: int
    blocks: int
    embedded_image_occurrences: int


class SourceStore(Protocol):
    def put(self, path: Path) -> Source: ...
    def resolve(self, source: Source) -> Path: ...


class Reader(Protocol):
    @property
    def info(self) -> ReaderInfo: ...
    def inspect(self, path: Path) -> Document: ...
    def pages(self, path: Path) -> Iterable[Page]: ...


class Repository(Protocol):
    def start(self, source: Source, acquisition: Acquisition, reader_info: ReaderInfo) -> str: ...
    def complete(self, run_id: str, document: Document, pages: Iterable[Page]) -> ExtractionResult: ...
    def fail(self, run_id: str, error: Exception) -> None: ...


@dataclass(frozen=True)
class TextFragment:
    """Horizontal geometry; source is (block, line, fragment) in a detail snapshot."""
    source: tuple[int, int, int]
    bbox: tuple[float, float, float, float]
