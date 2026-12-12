"""Compare mandatory independent platform reports; no hidden normalization."""
import json
import math
import sys
from pathlib import Path

from reader.character_observation import canonical

PLATFORMS={"linux","darwin","win32"}


def differences(a,b,path=()):
    if type(a) is not type(b):
        yield {"path":list(path),"kind":"TYPE","a":repr(a)[:200],"b":repr(b)[:200]}
    elif isinstance(a,dict):
        if a.keys()!=b.keys():
            yield {"path":list(path),"kind":"KEYS","a":sorted(a),"b":sorted(b)}
        for k in sorted(a.keys()&b.keys()):
            # Native channel JSON is kept as strings in product evidence.
            if k in ("rawdict_json","strict_rawdict_json","texttrace_json"):
                yield from differences(json.loads(a[k]),json.loads(b[k]),path+(k,))
            else:
                yield from differences(a[k],b[k],path+(k,))
    elif isinstance(a,list):
        if len(a)!=len(b):
            yield {"path":list(path),"kind":"LENGTH","a":len(a),"b":len(b)}
        for i,(x,y) in enumerate(zip(a,b)):
            yield from differences(x,y,path+(i,))
    elif a!=b:
        kind=("FLOAT_WITHIN_1E-5" if type(a) is float and math.isfinite(a) and math.isfinite(b)
              and abs(a-b)<=1e-5 else "VALUE")
        yield {"path":list(path),"kind":kind,"a":repr(a)[:200],"b":repr(b)[:200]}


def compare(paths):
    reports={}
    for path in paths:
        data=json.loads(path.read_text(encoding="utf-8"))
        platform=data["platform"]
        if platform in reports:
            raise ValueError("Duplicate platform report")
        reports[platform]=data
    if set(reports)!=PLATFORMS:
        raise ValueError("Missing mandatory platform report")
    baseline=reports["linux"]
    result={}
    passed=True
    for platform in ("win32","darwin"):
        other=reports[platform]
        stable=canonical(other["stable"])==canonical(baseline["stable"])
        native=list(differences(baseline["observations"],other["observations"]))
        # Report all native differences, including any tolerated numeric drift.
        # Integer values (e.g. glyph IDs) and all nonnumeric changes are strict.
        native_ok=all(d["kind"]=="FLOAT_WITHIN_1E-5" for d in native)
        result[platform]={"stable_exact":stable,"native_exact":not native,
                          "native_within_tolerance":native_ok,"native_differences":native}
        passed=passed and stable and native_ok
    return {"status":"PASS" if passed else "FAIL","baseline":"linux",
            "numeric_tolerance":1e-5,"results":result}


if __name__=="__main__":
    paths=sorted(Path(sys.argv[1]).rglob("platform.json"))
    out=compare(paths)
    Path(sys.argv[2]).write_text(canonical(out),encoding="utf-8")
    print(json.dumps(out,ensure_ascii=True)[:10000],flush=True)
    sys.exit(0 if out["status"]=="PASS" else 1)
