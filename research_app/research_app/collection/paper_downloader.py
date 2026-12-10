"""Explicit user-supplied public PDF URLs, no publisher bypass."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from ..core.contracts import Acquisition

@contextmanager
def acquire_pdf(url: str, *, timeout: float = 30, max_bytes: int = 100*1024*1024):
    if urlsplit(url).scheme not in {'http', 'https'} or not urlsplit(url).hostname:
        raise ValueError('Expected HTTP(S) URL')
    if timeout <= 0 or max_bytes <= 0:
        raise ValueError('Invalid download limits')
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'download.pdf'
        req = Request(url, headers={'User-Agent': 'ResearchApp/0.3', 'Accept': 'application/pdf'})
        with urlopen(req, timeout=timeout) as response, path.open('wb') as f:
            total = 0
            while chunk := response.read(1024*1024):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError('Download exceeds size limit')
                f.write(chunk)
            final = response.geturl()
        with path.open('rb') as f:
            if not f.read(5) == b'%PDF-':
                raise ValueError('Response is not a PDF')
        yield path, Acquisition('http', url, final)
