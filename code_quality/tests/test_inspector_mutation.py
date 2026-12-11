import copy
import unittest
from inspector_mutation import classify

class InspectorMutationTests(unittest.TestCase):
    def setUp(self):
        self.base={'plan_sha256':'p','policy_sha256':'q','runner_sha256':'r','rows':[
            {'id':'MV001','criterion':'QA-02-001','adapter':'architecture','kind':'defect','fixture':'x',
             'expected':'REJECT','classification':'MATCH'}]}
    def test_expected_defect_killed(self):
        bad=copy.deepcopy(self.base); bad['rows'][0]['classification']='FALSE_NEGATIVE'
        self.assertEqual(classify(self.base,bad,1,['MV001']),('KILLED',['MV001']))
    def test_clean_mutant_survived(self):
        self.assertEqual(classify(self.base,self.base,0,['MV001']),('SURVIVED',[]))
    def test_error_is_inconclusive(self):
        bad=copy.deepcopy(self.base); bad['rows'][0]['classification']='ERROR'
        self.assertEqual(classify(self.base,bad,1,['MV001'])[0],'INCONCLUSIVE')
    def test_identity_mismatch_is_inconclusive(self):
        bad=copy.deepcopy(self.base); bad['rows'][0]['id']='MV999'
        self.assertEqual(classify(self.base,bad,1,['MV001'])[0],'INCONCLUSIVE')
    def test_unexpected_detection_not_killed(self):
        bad=copy.deepcopy(self.base); bad['rows'][0]['classification']='FALSE_NEGATIVE'
        self.assertEqual(classify(self.base,bad,1,['MV999'])[0],'INCONCLUSIVE')
