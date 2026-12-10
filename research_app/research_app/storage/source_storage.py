"""Content-addressed source storage; atomic, no replacement of existing bytes."""
import hashlib
import os
import tempfile
from pathlib import Path
from ..core.contracts import Source


def digest(path: Path) -> str:
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

class LocalSourceStore:
    def __init__(self, root: Path, max_bytes: int = 100*1024*1024):
        self.root = Path(root)
        self.max_bytes = max_bytes
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, path: Path) -> Source:
        h = hashlib.sha256()
        size = 0
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            stage = Path(tmp) / 'source.pdf'
            with Path(path).open('rb') as src, stage.open('wb') as dst:
                head = src.read(5)
                if head != b'%PDF-':
                    raise ValueError('Missing PDF signature')
                for chunk in (head,):
                    size += len(chunk); h.update(chunk); dst.write(chunk)
                while chunk := src.read(1024*1024):
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise ValueError('Source exceeds size limit')
                    h.update(chunk); dst.write(chunk)
                if size > self.max_bytes:
                    raise ValueError('Source exceeds size limit')
                dst.flush(); os.fsync(dst.fileno())
            sha = h.hexdigest()
            key = f'{sha[:2]}/{sha}.pdf'
            target = self.root / key
            target.parent.mkdir(exist_ok=True)
            try:
                os.link(stage, target)
            except FileExistsError:
                if digest(target) != sha:
                    raise ValueError('Stored source integrity mismatch')
        return Source(sha, size, key)

    def resolve(self, source: Source) -> Path:
        key = f'{source.sha256[:2]}/{source.sha256}.pdf'
        if source.key != key or len(source.sha256) != 64 or any(c not in '0123456789abcdef' for c in source.sha256):
            raise ValueError('Invalid source key')
        path = self.root / key
        if path.stat().st_size != source.size or digest(path) != source.sha256:
            raise ValueError('Stored source integrity mismatch')
        return path
