import unittest
from .runner import blob_sha,verify_bytes,gt_counts,PLAN,load
class AcquisitionTests(unittest.TestCase):
    def test_blob(self):
        self.assertEqual(blob_sha(b''),'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391')
        verify_bytes(b'',{'bytes':0,'git_blob_sha1':blob_sha(b''),'path':'empty'})
        with self.assertRaises(ValueError):verify_bytes(b'a',{'bytes':1,'git_blob_sha1':blob_sha(b'b'),'path':'bad'})
    def test_counts(self):
        self.assertEqual(gt_counts([{'type':'display-formula','data':'x'},{'type':'inline-formula','data':'y'}]),{'display-formula':1,'inline-formula':1})
        with self.assertRaises(ValueError):gt_counts([{'type':'text'}])
    def test_scope(self):
        p=load(PLAN);s=p['synthetic']['files']
        self.assertEqual(len(s),201)
        self.assertEqual(len({x['path'] for x in s}),201)
        self.assertEqual(sum(x['path'].endswith('.pdf') for x in s),100)
        self.assertEqual(sum(x['path'].endswith('.json') for x in s),100)
        self.assertEqual(len(p['tfd']['docs']),2)
