"""Compare native image evidence from each mandatory operating system."""
import json
from pathlib import Path
import sys


def compare(root):
    reports={}
    for path in sorted(root.rglob("image.json")):
        report=json.loads(path.read_text(encoding="utf-8"))
        os=report["platform"]
        if os in reports:
            raise ValueError("Duplicate platform")
        reports[os]=report
    if set(reports)!={"linux","win32","darwin"}:
        raise ValueError("Missing mandatory platform")
    base=reports["linux"]["rows"]
    keys=("paper","page","source_sha256","counts","stable_sha256")
    results={}
    for os,report in reports.items():
        rows=report["rows"]
        stable=[{k:r[k] for k in keys} for r in rows]==[{k:r[k] for k in keys} for r in base]
        drift=[{"paper":a["paper"],"page":a["page"]} for a,b in zip(base,rows)
               if a["native_sha256"]!=b["native_sha256"]]
        results[os]={"local_status":report["status"],"stable_records_exact":stable,
                     "native_hash_drift_pages":len(drift),"native_hash_drift":drift}
    ok=all(v["local_status"]=="PASS" and v["stable_records_exact"] for v in results.values())
    return {"status":"PASS" if ok else "FAIL","scope":"Native image evidence, not original PDF completeness",
            "native_numeric_equivalence":"NOT_EVALUATED_BY_HASH_COMPARISON","results":results}


if __name__=="__main__":
    result=compare(Path(sys.argv[1]))
    Path(sys.argv[2]).write_text(json.dumps(result,indent=2,sort_keys=True),encoding="utf-8")
    print("IMAGE_COMPARE "+json.dumps(result,sort_keys=True),flush=True)
    raise SystemExit(0 if result["status"]=="PASS" else 1)
