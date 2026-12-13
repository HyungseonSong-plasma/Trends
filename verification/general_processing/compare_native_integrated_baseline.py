"""One cross-platform report for G04-G12, preserving per-stage evidence."""
import json
from pathlib import Path
import sys
from .compare_native_vector_baseline import compare as vector_compare


def compare(root):
    vectors=vector_compare(root)
    reports={}
    for path in sorted(root.rglob("integrated.json")):
        report=json.loads(path.read_text(encoding="utf-8"))
        key=report["platform"]
        if key in reports:
            raise ValueError("Duplicate platform")
        reports[key]=report
    if set(reports)!={"linux","win32","darwin"}:
        raise ValueError("Missing mandatory platform")
    base=reports["linux"]["rows"]
    keys=("paper","page","source_sha256","counts","font_status","font_payload_statuses",
          "font_cmap_statuses","stable_sha256")
    results={}
    for os,report in reports.items():
        rows=report["rows"]
        stable=[{k:r[k] for k in keys} for r in rows]==[{k:r[k] for k in keys} for r in base]
        drift=[{"paper":a["paper"],"page":a["page"],"channels":[k for k,v in a["channel_sha256"].items()
                  if v!=b["channel_sha256"][k]]} for a,b in zip(base,rows)
               if a["channel_sha256"]!=b["channel_sha256"]]
        results[os]={"local_status":report["status"],"stable_structure_exact":stable,
                     "stages":report["stages"],"native_hash_drift_pages":len(drift),"native_hash_drift":drift}
    ok=vectors["status"]=="PASS" and all(v["local_status"]=="PASS" and v["stable_structure_exact"]
                                        for v in results.values())
    return {"status":"PASS" if ok else "FAIL","scope":"G04-G12 native and existing integration comparison",
            "G04":vectors,"G05_G12":results,
            "native_numeric_equivalence":"NOT_EVALUATED_BY_HASH_COMPARISON",
            "engine_role":"INTERIM_ENGINE","target_engine":"RBE_OWNED",
            "transition_status":"REPLACEMENT_REQUIRED_DEFERRED"}


if __name__=="__main__":
    result=compare(Path(sys.argv[1]))
    Path(sys.argv[2]).write_text(json.dumps(result,indent=2,sort_keys=True),encoding="utf-8")
    print("INTEGRATED_COMPARE "+json.dumps(result,sort_keys=True),flush=True)
    raise SystemExit(0 if result["status"]=="PASS" else 1)
