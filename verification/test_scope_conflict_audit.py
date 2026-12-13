import unittest
from dataclasses import replace
from types import SimpleNamespace
from math_engine.scope_conflict_audit import audit_pair
from math_engine.semantic_admission import LayoutAdmission,admission_reasons,require_admission
from math_engine.semantic import ValidationReport,ValidationFinding,ValidationLayer,ValidationStatus
from math_engine.forest_composition import restore
from verification.test_forest_composition import fixture,alt,script
def L(k):return ("LEAF",k)
def N(k,**slots):return ("NODE",k,tuple(sorted(slots.items())))
def g(text,x,y,h,w):return SimpleNamespace(text=text,origin=(x,y),size=h,bbox=(x,y-h*.8,x+w,y+h*.2))
class AuditTests(unittest.TestCase):
    def test_prefix_and_missing_agreement(self):
        a,b,c,d=("R:0:0:"+str(i)+":0" for i in range(4))
        raw={a:g("e",10,30,10,5),b:g("−",15,26,7,5),c:g("η",20,26,7,4),d:g("2",24,23,5,3)}
        outer=N("SCRIPT_LAYOUT",base=(L(a),),upper=(L(b),N("SCRIPT_LAYOUT",base=(L(c),),upper=(L(d),))))
        child=N("SCRIPT_LAYOUT",base=(L(a),),upper=(L(b),))
        succ={a:b,b:c,c:d}
        self.assertEqual(audit_pair(outer,child,raw,set(raw),succ)["status"],"PARTIAL_ORDERED_SLOT_PREFIX")
        self.assertEqual(audit_pair(outer,child,raw,set(raw)-{c},succ)["status"],"UNRESOLVED_CONTAINMENT")
    def test_skipped_nested(self):
        a,b,c=("R:0:0:"+str(i)+":0" for i in range(3))
        raw={a:g("n",10,30,10,6),b:g("e",16,31.5,7,3),c:g("L",19,32.5,5,4)}
        child=N("SCRIPT_LAYOUT",base=(L(a),),lower=(L(c),))
        outer=N("SCRIPT_LAYOUT",base=(L(a),),lower=(N("SCRIPT_LAYOUT",base=(L(b),),lower=(L(c),)),))
        out=audit_pair(outer,child,raw,set(raw),{a:b,b:c})
        self.assertEqual(out["status"],"COMPETING_DIRECT_VS_NESTED_ATTACHMENT")
        self.assertEqual(out["skipped_leaves"],(b,))
        self.assertEqual(out["selection"],"NONE")
    def test_overlaid_mark(self):
        o,a,m,b=("R:0:0:"+str(i)+":0" for i in range(4))
        raw={o:g("√",2,25,10,8),a:g("n",10,30,10,6),m:g("¯",11,30,10,5),b:g("e",16,31.5,7,3)}
        outer=N("SQUARE_ROOT_LAYOUT",operator=(L(o),),scope=(N("SEQUENCE_LAYOUT",items=(L(a),L(m),L(b))),))
        child=N("SCRIPT_LAYOUT",base=(L(a),),lower=(L(b),))
        self.assertEqual(audit_pair(outer,child,raw,set(raw),{})["status"],"OVERLAID_MARK_ORDER_AMBIGUITY")
        self.assertEqual(audit_pair(outer,child,raw,set(raw)-{m},{})["status"],"OVERLAID_MARK_WITH_UNVERIFIED_API_LINK")
    def test_gate_requires_selection_and_review(self):
        graph,forest=restore(fixture(alt("a",[script("a",0,1)],["a"],{0,1})))
        self.assertIn("NO_EXPLICIT_SELECTION",admission_reasons(forest,None))
        forest=replace(forest,selected_alternative_id="a")
        findings=tuple(ValidationFinding(k,ValidationStatus.PASS if k==ValidationLayer.STRUCTURE else ValidationStatus.NOT_EVALUATED,"fixture",("review",) if k==ValidationLayer.STRUCTURE else ()) for k in ValidationLayer)
        review=ValidationReport(forest.id,"fixture-v1","fixture-independent-reviewer",findings)
        claim=LayoutAdmission(forest.id,"a",ValidationStatus.PASS,ValidationStatus.PASS,ValidationStatus.NOT_APPLICABLE,("scope",),("ambiguity",),("no operator",),tuple(r.local_id for r in forest.alternatives[1].residual),("residual review",),"fixture attestation",review)
        self.assertEqual(admission_reasons(forest,claim),())
        for changed in (replace(claim,independent_review_attestation=None),replace(claim,excluded_residual_ids=()),replace(claim,forest_id="bad"),replace(claim,scope_status=ValidationStatus.UNKNOWN),replace(claim,operator_evidence=())):
            with self.assertRaises(ValueError):require_admission(forest,changed)
if __name__=="__main__":unittest.main()
