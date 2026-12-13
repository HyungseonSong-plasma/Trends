"""Compare independent native baseline reports, without hiding snapshot drift."""
import json
from pathlib import Path
import sys


def compare(root):
    reports={}
    for path in sorted(root.rglob("native.json")):
        report=json.loads(path.read_text(encoding="utf-8"))
        key=report["platform"]
        if key in reports:
            raise ValueError("Duplicate platform")
        reports[key]=report
    if set(reports)!={"linux","win32","darwin"}:
        raise ValueError("Missing mandatory platform")
    baseline=reports["linux"]
    keys=("paper","page","source_sha256","raw_chars","strict_chars","trace_records",
          "trace_categories","trace_paint_records","trace_ref_sha256")
    hashes=("rawdict_sha256","strict_sha256","trace_sha256")
    results={}
    for os,report in reports.items():
        rows=report["rows"]
        stable=[{k:r[k] for k in keys} for r in rows]
        reference=[{k:r[k] for k in keys} for r in baseline["rows"]]
        exact=stable==reference
        drift=[{"paper":a["paper"],"page":a["page"],
                "channels":[k for k in hashes if a[k]!=b[k]]}
               for a,b in zip(baseline["rows"],rows)
               if any(a[k]!=b[k] for k in hashes)]
        results[os]={"local_fidelity":report["status"],"stable_records_exact":exact,
                     "snapshot_hash_drift_pages":len(drift),"snapshot_hash_drift":drift}
    ok=all(v["local_fidelity"]=="PASS" and v["stable_records_exact"] for v in results.values())
    return {"status":"PASS" if ok else "FAIL","scope":"Native output fidelity and stable record comparison",
            "native_numeric_equivalence":"NOT_EVALUATED_BY_HASH_COMPARISON",
            "note":"Differing native snapshot hashes are recorded, not classified as geometry equivalence.",
            "results":results}


if __name__=="__main__":
    result=compare(Path(sys.argv[1]))
    Path(sys.argv[2]).write_text(json.dumps(result,indent=2,sort_keys=True),encoding="utf-8")
    print("NATIVE_COMPARE "+json.dumps(result,sort_keys=True),flush=True)
    raise SystemExit(0 if result["status"]=="PASS" else 1)
