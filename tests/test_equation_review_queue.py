import unittest
from types import SimpleNamespace as S
from unittest.mock import patch
from document.equation_containment import QueueKey
from document.equation_review_queue import select_review_queue,review_object,inspect_equation_review_queue
from document.evidence import Evidence
from verification.equation_design_fixture import fixture,PLAN,load
from test_equation_source_conflicts import obj

def report(alias=False,multiple=False):
    old=obj([0],label=None);new=obj([0,1,2],status='REVIEW_ONLY',label_only=True)
    candidates=[old]+([obj([1],label=None)] if multiple else [])
    m=S(legacy=(),prototype=S(candidates=candidates),decisions=[S(links=()) for _ in candidates])
    seed=S(baseline=S(baseline=m),decisions=[])
    keys=tuple(QueueKey('prototype',i) for i in range(len(candidates)))
    q=S(baseline=seed,preferred=keys)
    alias_report=S(baseline=q,decisions=[S(proposal=new)] if alias else [])
    return S(baseline=alias_report,decisions=[S(proposal=new,competing_labels=(),disposition='EXISTING_CONFLICT',page=1,label='1')])

class ReviewQueueTests(unittest.TestCase):
    def test_unique_replacement_preserves_source(self):
        r=report();q=select_review_queue(r)
        self.assertEqual(q.original,(QueueKey('prototype',0),))
        self.assertEqual(q.preferred,(QueueKey('component',0),))
        self.assertEqual(q.decisions[0].disposition,'PREFERRED_REVIEW')
        self.assertEqual(len(q.decisions[0].added_refs),2)
        self.assertIs(review_object(q,q.original[0]),r.baseline.baseline.baseline.baseline.baseline.prototype.candidates[0])
        self.assertIs(review_object(q,q.preferred[0]),r.decisions[0].proposal)
        self.assertIs(q.baseline,r)
    def test_unsafe_targets_and_aliases(self):
        for r,status in [(report(alias=True),'ALIAS_CONFLICT'),(report(multiple=True),'NONUNIQUE_TARGET')]:
            q=select_review_queue(r)
            self.assertEqual(q.original,q.preferred)
            self.assertEqual(q.decisions[0].disposition,status)
    def test_verified_api(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            q=inspect_equation_review_queue(*args);self.assertEqual(m.call_count,1)
        self.assertEqual(q,inspect_equation_review_queue(*args))
        self.assertEqual(q.original,q.baseline.baseline.baseline.preferred)

    def test_s3_summary_replay_contract(self):
        from verification.equation_review_queue_probe import validate_s3_replay,S3
        old=load(S3)
        self.assertNotIn('rows',old)
        prior={**old,'rows':[{}]*21}
        validate_s3_replay(prior,old)
        prior['lost']=['unexpected']
        with self.assertRaises(ValueError):validate_s3_replay(prior,old)
