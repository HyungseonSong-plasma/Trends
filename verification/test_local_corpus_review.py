import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from verification.local_corpus_review import preflight
from verification.doclaynet_reference.runner import digest


class LocalCorpusTests(unittest.TestCase):
    def test_existing_source_only(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            raw=b"fixture"
            manifest={"papers":[["P","p.pdf","v1","development",1,len(raw),digest(raw)]]}
            with self.assertRaisesRegex(ValueError,"no download fallback"):
                preflight(root,manifest)
            self.assertEqual(list(root.iterdir()),[])
            (root/"p.pdf").write_bytes(raw)
            preflight(root,manifest)
            (root/"p.pdf").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"identity drift"):
                preflight(root,manifest)

    def test_traversal_rejected(self):
        with TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError,"Unsafe local filename"):
                preflight(Path(d),{"papers":[["P","../p.pdf","v1","development",1,0,"x"]]})


if __name__=="__main__":
    unittest.main()
