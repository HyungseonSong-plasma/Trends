"""Read-only native character evidence for an existing successful raw run."""
import hashlib
from reader.character_observation import capture, MAX_SOURCE_BYTES
from reader.pdf_reader import PDFReader
from reader.native_character_transport import capture_operands
from reader.native_character_streams import capture_stream_operands
from reader.native_character_mapping import capture_mapping
from reader.native_character_correspondence import capture_correspondence


class CharacterObservationService:
    def __init__(self, store, repository):
        self.store=store
        self.repository=repository

    def read_page(self, run_id, page_number):
        """Reproduce one page from the exact reader/source of a successful run."""
        return capture(self._read_source(run_id,page_number),page_number)

    def read_source_operands(self,run_id,page_number):
        """Opt-in normalized byte evidence; original lexical identity not evaluated."""
        return capture_operands(self._read_source(run_id,page_number),page_number)

    def read_source_operands_extended(self,run_id,page_number):
        """Version 2 array and Form operand evidence, opt-in and read-only."""
        return capture_stream_operands(self._read_source(run_id,page_number),page_number)

    def read_declared_mapping(self,run_id,page_number):
        """Read declared Unicode mappings with source operand evidence; no glyph linkage."""
        return capture_mapping(self._read_source(run_id,page_number),page_number)

    def read_correspondence(self,run_id,page_number):
        """Conditional normalized source-code to native paint observation links."""
        return capture_correspondence(self._read_source(run_id,page_number),page_number)

    def _read_source(self,run_id,page_number):
        if type(page_number) is not int or page_number<1:
            raise ValueError("Invalid page number")
        source=self.repository.source_for_run(run_id,PDFReader.info)
        if not 0<source.size<=MAX_SOURCE_BYTES:
            raise ValueError("Source exceeds observation limit")
        path=self.store.resolve(source)
        # Read bounded bytes and verify the actual immutable snapshot used by the engine,
        # not merely the file contents checked earlier by resolve().
        with path.open("rb") as f:
            data=f.read(source.size+1)
        if len(data)!=source.size or hashlib.sha256(data).hexdigest()!=source.sha256:
            raise ValueError("Source observation integrity mismatch")
        return data
