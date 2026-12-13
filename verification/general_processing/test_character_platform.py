"""Mandatory cross-platform controls, no OS-dependent skips."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory

from reader.native_worker_limits import supported_platform
from reader.native_character_transport import capture_operands
from reader.native_character_streams import capture_stream_operands
from reader.native_character_mapping import capture_mapping
from reader.native_character_correspondence import capture_correspondence
from reader.character_observation import canonical
from .character_occurrence_audit import CASES,fixture
from .test_declared_character_mapping import cmap,composite
from .test_product_variable_mapping import fixture as mixed_fixture


def probe(body,timeout=10):
    return subprocess.run([sys.executable,"-I","-c",body],capture_output=True,timeout=timeout)


class PlatformTests(unittest.TestCase):
    def test_supported_and_real_guard(self):
        self.assertTrue(supported_platform())
        p=probe("from reader.native_worker_limits import install_limits; install_limits(1024*1024*1024,5,1024*1024); print('READY',flush=True)")
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.strip(),b"READY")

    def test_actual_memory_limit(self):
        p=probe("from reader.native_worker_limits import install_limits; install_limits(256*1024*1024,5,1024*1024); print('READY',flush=True); x=bytearray(384*1024*1024); print('UNBOUNDED',flush=True)")
        self.assertIn(b"READY",p.stdout,p.stderr)
        self.assertNotIn(b"UNBOUNDED",p.stdout)
        self.assertNotEqual(p.returncode,0)

    def test_actual_cpu_limit(self):
        p=probe("from reader.native_worker_limits import install_limits\ninstall_limits(1024*1024*1024,1,1024*1024)\nprint('READY',flush=True)\nwhile True: pass",timeout=10)
        self.assertIn(b"READY",p.stdout,p.stderr)
        self.assertNotEqual(p.returncode,0)

    def test_output_bound_and_utf8(self):
        p=probe("from reader.native_worker_limits import write_record; write_record(chr(945),2)")
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout,b"\xce\xb1")
        p=probe("from reader.native_worker_limits import write_record; write_record(chr(945),1)")
        self.assertNotEqual(p.returncode,0)
        self.assertEqual(p.stdout,b"")

    def test_wall_timeout_and_failure(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            probe("import time; time.sleep(30)",timeout=0.5)
        p=probe("raise SystemExit(17)")
        self.assertEqual(p.returncode,17)
        data=fixture(CASES[0][1],False,False)
        for api in (capture_operands,capture_stream_operands,capture_mapping,capture_correspondence):
            with patch("subprocess.run",side_effect=subprocess.TimeoutExpired("worker",1)):
                self.assertEqual(api(data,1)["reason"],"WORKER_TIMEOUT")
            with patch("subprocess.run",return_value=subprocess.CompletedProcess([],17)):
                self.assertEqual(api(data,1)["reason"],"WORKER_FAILED")

    def test_installed_apis_and_platform_projection(self):
        cases=[
            ("ascii",fixture(CASES[0][1],False,False),"ABCDEFGH",8),
            ("overprint",fixture(CASES[1][1],False,False),"XX",2),
            ("ligature",composite(cmap(2,b"3 beginbfchar\n<0001> <03B1>\n<0002> <00660069>\n<0003> <D835DEFC>\nendbfchar")),"\u03b1fi\U0001d6fc",3),
        ]
        stable={}
        observations={}
        for name,data,expected,nlinks in cases:
            a=capture_operands(data,1)
            b=capture_stream_operands(data,1)
            c=capture_mapping(data,1)
            d=capture_correspondence(data,1)
            self.assertEqual(a["status"],"CONDITIONAL_MATCH",a["reason"])
            self.assertEqual(b["status"],"CONDITIONAL_MATCH",b["reason"])
            self.assertEqual(c["mapping_status"],"MAPPED",c["reason"])
            self.assertEqual(d["status"],"CONDITIONAL_MATCH",d["reason"])
            self.assertEqual(d["mapping"],c)
            self.assertEqual(c["transport"],b)
            self.assertEqual(len(d["links"]),nlinks)
            self.assertEqual("".join(chr(cp) for l in d["links"] for cp in l["unicode_codepoints"]),expected)
            stable[name]={"source_sha256":hashlib.sha256(data).hexdigest(),"v1":a,"stream":b,
                          "mapping":c,"links":d["links"],
                          "trace_refs":[[t["span_index"],t["char_index"],t["codepoint"]]
                                        for t in d["observation"]["trace_refs"]]}
            observations[name]=d["observation"]
        mixed=capture_mapping(mixed_fixture(),1)
        self.assertEqual(mixed["mapping_status"],"MAPPED",mixed["reason"])
        self.assertEqual([c["cid"] for o in mixed["operands"] for c in o["codes"]],[1,2,3,4,5])
        stable["mixed"]=mixed
        destination=os.environ.get("RBE_PLATFORM_REPORT")
        if destination:
            Path(destination).write_text(canonical({"platform":sys.platform,"stable":stable,
                                                   "observations":observations}),encoding="utf-8")


if __name__=="__main__":
    unittest.main()
