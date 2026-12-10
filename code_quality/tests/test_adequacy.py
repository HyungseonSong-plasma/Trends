import tempfile
import unittest
from pathlib import Path
from adequacy import campaign, classify_mutant, discovery, retirement
from versioning import digest, snapshot


def run(status='PASS', **counts):
    return {'execution_status': status, 'input_mutation': False, 'case_ids': ['T.a', 'T.b'],
            'counts': dict(tests=2, failures=0, errors=0, skipped=0,
                           expected_failures=0, unexpected_successes=0) | counts}


class AdequacyTests(unittest.TestCase):
    def test_mutant_outcomes(self):
        self.assertEqual(classify_mutant(run(), run('FAIL', failures=1), 'VALID'), 'KILLED')
        self.assertEqual(classify_mutant(run(), run(), 'VALID'), 'SURVIVED')
        for candidate in (run('ERROR', errors=1), run(tests=1), run(skipped=1), run('FAIL'), run(expected_failures=1)):
            self.assertEqual(classify_mutant(run(), candidate, 'VALID'), 'INCONCLUSIVE')
        self.assertEqual(classify_mutant(run(), run(), 'STALE'), 'INCONCLUSIVE')
        self.assertEqual(classify_mutant(run('FAIL', failures=1), run(), 'VALID'), 'INCONCLUSIVE')

    def test_case_identity_mismatch(self):
        for ids in (['T.a', 'T.c'], ['T.a', 'T.a'], None, ['T.b', 'T.a']):
            self.assertEqual(classify_mutant(run(), {**run(), 'case_ids': ids}, 'VALID'), 'INCONCLUSIVE')

    def test_retirement_missing_criterion(self):
        links = {'A': ['C1', 'C2'], 'B': ['C1'], 'C': ['C2']}
        self.assertEqual(retirement('A', links, ['B'], 'duplicate', 'a'*64)['missing_criteria'], ['C2'])
        self.assertEqual(retirement('A', links, ['B'], 'duplicate', 'a'*64)['status'], 'BLOCKED')
        self.assertEqual(retirement('A', links, ['B', 'C'], 'duplicate', 'a'*64)['status'], 'REVIEW_REQUIRED')
        for ids in ([], ['A'], ['B','B'], ['Z']):
            with self.assertRaises(ValueError): retirement('A', links, ids, 'duplicate', 'a'*64)
        with self.assertRaises(ValueError): retirement('A', links, ['B'], 'duplicate', 'wrong')

    def test_discovery_not_verified(self):
        self.assertEqual(discovery('C1', 'boundary missed', 'explicit mutant', 'a'*64)['status'], 'RECORDED_UNVERIFIED')
        with self.assertRaises(ValueError): discovery('C1', '', 'method', 'a'*64)

    def test_guardrails(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);target=p/'target';spec=p/'spec';target.mkdir();spec.mkdir()
            f=target/'source.py';f.write_text('x = 1\n'); sha=digest(f.read_bytes())
            m=dict(id='M001',path='source.py',criterion='C1',sha256=sha,before='1',after='2')
            args=(target,spec,p/'out','discover',['.'])
            with self.assertRaises(ValueError): campaign(*args,[m])
            for bad in ({**m,'sha256':'0'*64},{**m,'before':'missing'}, {**m,'after':'1'}, {**m,'path':'../source.py'}):
                with self.assertRaises(ValueError): campaign(*args,[bad],trusted=True)
            with self.assertRaises(ValueError): campaign(*args,[m,m],trusted=True)
            self.assertFalse((p/'out').exists())
            self.assertEqual(f.read_text(),'x = 1\n')

    def test_actual_campaign(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);target=p/'target';spec=p/'spec';target.mkdir();spec.mkdir()
            f=target/'source.py';f.write_text('def positive(x):\n    return x > 0\n')
            (target/'test_source.py').write_text('import unittest\nfrom source import positive\nclass T(unittest.TestCase):\n def test_zero(self): self.assertFalse(positive(0))\n def test_one(self): self.assertTrue(positive(1))\n')
            sha=digest(f.read_bytes()); old=snapshot(target)
            muts=[dict(id='M001',path='source.py',criterion='C1',sha256=sha,before='x > 0',after='x >= 0'),
                  dict(id='M002',path='source.py',criterion='C1',sha256=sha,before='x > 0',after='x != 0')]
            result=campaign(target,spec,p/'out','discover',['.'],muts,trusted=True)
            self.assertEqual(result['counts'],{'KILLED':1,'SURVIVED':1,'INCONCLUSIVE':0})
            self.assertEqual(result['status'],'RECORDED')
            self.assertEqual(snapshot(target),old)
            self.assertTrue((p/'out'/'M001'/'run.json').exists())
            self.assertEqual(result['plan_sha256'], digest((p/'out'/'plan.json').read_bytes()))

    def test_failed_baseline_blocks_mutation(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);target=p/'target';spec=p/'spec';target.mkdir();spec.mkdir()
            f=target/'source.py';f.write_text('x = 1\n')
            (target/'test_source.py').write_text('import unittest\nclass T(unittest.TestCase):\n def test_bad(self): self.fail()\n')
            m=dict(id='M001',path='source.py',criterion='C1',sha256=digest(f.read_bytes()),before='1',after='2')
            result=campaign(target,spec,p/'out','discover',['.'],[m],trusted=True)
            self.assertEqual(result['status'],'BLOCKED')
            self.assertEqual(result['mutations'],[])
            self.assertFalse((p/'out'/'M001').exists())
