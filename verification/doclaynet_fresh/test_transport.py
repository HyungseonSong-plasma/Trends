import io
import json
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from .transport import Transport,PacedRangeReader,server_delay,verified_download
from .checkpoint import checkpoint_entry,persist,restore,status
from verification.doclaynet_reference.runner import digest


class FakeClock:
    def __init__(self):
        self.now=0
    def sleep(self,seconds):
        self.now+=seconds
    def time(self):
        return self.now


def transport(**kwargs):
    c=FakeClock()
    return Transport(sleep=c.sleep,clock=c.time,wall=lambda:0,**kwargs)


def http_error(code,headers=None):
    return HTTPError("https://example.invalid",code,"fixture",headers or {},io.BytesIO())


class TransportTests(unittest.TestCase):
    def test_retry_after_and_reset(self):
        self.assertEqual(server_delay({"Retry-After":"120","RateLimit":"r=0; t=180"},0),180)
        self.assertEqual(server_delay({"Retry-After":"Thu, 01 Jan 1970 00:02:00 GMT"},0),120)

    def test_429_recovery(self):
        t=transport()
        with patch("verification.doclaynet_fresh.transport.request",side_effect=[http_error(429,{"Retry-After":"90"}),self.response()]) as request:
            r=PacedRangeReader("https://example.invalid",10,[10],t)
            self.assertEqual(r.read(3),b"abc")
            self.assertEqual(r.tell(),3)
            self.assertEqual(r.budget,[7])
            self.assertEqual(request.call_args_list[0],request.call_args_list[1])
        self.assertEqual(t.retry_wait,90)
        self.assertEqual(t.retries,1)

    @staticmethod
    def response():
        from unittest.mock import MagicMock
        r=MagicMock()
        r.__enter__.return_value=r
        r.status=206
        r.headers={"Content-Range":"bytes 0-2/10"}
        r.read.return_value=b"abc"
        return r

    def test_retry_budget_fail_closed(self):
        t=transport(max_delay=100)
        with self.assertRaisesRegex(ValueError,"exceeds bounded"):
            t.call(lambda: (_ for _ in ()).throw(http_error(429,{"Retry-After":"101"})))

    def test_non_retryable_error(self):
        t=transport()
        with self.assertRaises(HTTPError):
            t.call(lambda: (_ for _ in ()).throw(http_error(403)))
        self.assertEqual(t.retries,0)

    def test_invalid_range_not_retried(self):
        t=transport()
        r=self.response()
        r.headers={"Content-Range":"bytes 1-3/10"}
        with patch("verification.doclaynet_fresh.transport.request",return_value=r) as request:
            with self.assertRaisesRegex(ValueError,"Incorrect byte range"):
                PacedRangeReader("https://example.invalid",10,[10],t).read(3)
            self.assertEqual(request.call_count,1)

    def test_full_download_integrity_failure_not_retried(self):
        t=transport()
        with TemporaryDirectory() as d:
            p=Path(d)/"source"
            def fail(*args):
                p.write_bytes(b"partial")
                raise ValueError("Shard SHA256 mismatch")
            with patch("verification.doclaynet_fresh.transport.download",side_effect=fail) as call:
                with self.assertRaisesRegex(ValueError,"SHA256 mismatch"):
                    verified_download(t,"https://example.invalid",p,"x",10)
                self.assertEqual(call.call_count,1)
            self.assertFalse(p.exists())


class CheckpointTests(unittest.TestCase):
    def test_partial_resume_and_digest_guard(self):
        spec={"path":"data/train-00000-of-00072.parquet","sha256":"x","bytes":10}
        records=[{"shard":spec["path"],"row":0}]
        with TemporaryDirectory() as d:
            root=Path(d)
            cp=root/"cp"
            cp.mkdir()
            entries=[]
            persist(cp,0,checkpoint_entry(spec,records,7),entries,{"revision":"r"},"plan")
            self.assertFalse(json.loads((cp/"checkpoint-status.json").read_text())["complete"])
            archive=root/"cp.zip"
            with zipfile.ZipFile(archive,"w") as z:
                for f in cp.iterdir():
                    z.write(f,f.name)
            target=root/"restore"
            target.mkdir()
            budget=[10]
            recovered,_=restore(archive,digest(archive.read_bytes()),[spec],{"revision":"r"},"plan",budget,target)
            self.assertEqual(recovered[0]["records"],records)
            self.assertEqual(budget,[3])
            with self.assertRaisesRegex(ValueError,"archive digest mismatch"):
                restore(archive,"wrong",[spec],{"revision":"r"},"plan",[10],target)

    def test_source_pin_mismatch(self):
        from .checkpoint import validate_entry
        spec={"path":"a","sha256":"x","bytes":10}
        entry=checkpoint_entry(spec,[{"shard":"a","row":0}],1)
        with self.assertRaisesRegex(ValueError,"source pin mismatch"):
            validate_entry(entry,{**spec,"sha256":"y"})


if __name__=="__main__":
    unittest.main()
