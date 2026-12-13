"""Validate local responses. Canonical response hash, not a signature or attestation verifier."""
import argparse,json
from pathlib import Path
from math_engine.layout_review import validate_blind,validate_comparison
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("blind_manifest",type=Path)
    p.add_argument("blind_response",type=Path)
    p.add_argument("--comparison-manifest",type=Path)
    p.add_argument("--comparison-response",type=Path)
    a=p.parse_args()
    b,r=[json.loads(v.read_text()) for v in (a.blind_manifest,a.blind_response)]
    if a.comparison_manifest and a.comparison_response:
        c,z=[json.loads(v.read_text()) for v in (a.comparison_manifest,a.comparison_response)]
        result=validate_comparison(b,r,c,z)
    elif not a.comparison_manifest and not a.comparison_response:
        result={"blind_response_sha256":validate_blind(b,r),"semantic_admission":"BLOCKED"}
    else:p.error("Both comparison arguments required")
    print(json.dumps(result,sort_keys=True))
if __name__=="__main__":main()
