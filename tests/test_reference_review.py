import copy
import unittest
from verification.reference_review import REVIEW,load,packet,validate_packet,intersection,observed_category,features

class ReferenceReviewTests(unittest.TestCase):
    def test_packet_frozen(self):
        p=load(REVIEW/'reviewer_packet.json');validate_packet(p)
        self.assertEqual(len(p['pages']),21)
        self.assertEqual(sum(len(x['objects']) for x in p['pages']),55)
        self.assertEqual(sum(len(x['scopes']) for x in p['pages']),63)
    def test_no_fabricated_approval(self):
        p=packet();p['pages'][0]['objects'][0]['decision']='CONFIRM'
        with self.assertRaises(ValueError):validate_packet(p)
    def test_missing_scope(self):
        p=packet();p['pages'][0]['scopes'].pop()
        with self.assertRaises(ValueError):validate_packet(p)
    def test_source_pin(self):
        p=packet();p['pages'][0]['sha256']='0'*64
        with self.assertRaises(ValueError):validate_packet(p)
    def test_no_predictions_in_packet(self):
        p=packet()
        self.assertTrue(all('candidates' not in x and all('iou' not in o for o in x['objects']) for x in p['pages']))
    def test_intersection(self):
        self.assertEqual(intersection([0,0,2,2],[1,1,3,3]),1)
        self.assertEqual(intersection([0,0,2,2],[2,1,3,3]),0)
    def test_categories(self):
        self.assertEqual(observed_category(True,True,True),'CANDIDATE_INTERSECTION')
        self.assertEqual(observed_category(False,True,True),'SEED_INTERSECTION_WITHOUT_CANDIDATE_INTERSECTION')
        self.assertEqual(observed_category(False,False,True),'RAW_TEXT_INTERSECTION_WITHOUT_SEED')
        self.assertEqual(observed_category(False,False,False),'NO_RAW_TEXT_INTERSECTION')
    def test_number_features(self):
        self.assertTrue(features('a=b (2a)')['number_suffix'])
        self.assertFalse(features('a=b (2*)')['number_suffix'])
        self.assertTrue(features('a=b')['math_marker'])
