"""One-way dependency interfaces; implementation and adoption are separate."""
from pathlib import Path
from typing import Protocol
from .source import PageIR, SourceRef
from .spatial import SpatialGraph
from .layout import ParseForest
from .semantic import SemanticAST, ValidationReport

class PageAdapter(Protocol):
    def read_page(self, path: Path, page: int) -> PageIR: ...

class SpatialAnalyzer(Protocol):
    def analyze(self, page: PageIR) -> SpatialGraph: ...

class LayoutParser(Protocol):
    def parse(self, page: PageIR, graph: SpatialGraph, universe: tuple[SourceRef,...]) -> ParseForest: ...

class SemanticInterpreter(Protocol):
    def interpret(self, forest: ParseForest) -> SemanticAST: ...

class Validator(Protocol):
    def validate(self, target: object) -> ValidationReport: ...
