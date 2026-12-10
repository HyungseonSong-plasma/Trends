"""Application orchestration; storage and parsing are injected."""
from pathlib import Path
from .contracts import Acquisition, ExtractionResult, Reader, Repository, SourceStore

class IngestionService:
    def __init__(self, store: SourceStore, repository: Repository, reader: Reader):
        self.store, self.repository, self.reader = store, repository, reader

    def ingest(self, path: Path, acquisition: Acquisition | None = None) -> ExtractionResult:
        path = Path(path)
        source = self.store.put(path)
        run = self.repository.start(source, acquisition or Acquisition('local', path.name), self.reader.info)
        try:
            original = self.store.resolve(source)
            document = self.reader.inspect(original)
            return self.repository.complete(run, document, self.reader.pages(original))
        except Exception as exc:
            self.repository.fail(run, exc)
            raise
