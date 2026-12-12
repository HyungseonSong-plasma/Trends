# DevPolicy integration — REV-02A (candidate)

Trends consumes the common policy, Trends profile, resolver, inspector and controller from a **separate pinned checkout** of [DevPolicy](https://github.com/HyungseonSong-plasma/devpolicy/tree/167a635ad3640a0a3fd86378638cf1b0f8a5f2cd). No policy source is vendored. Product packaging, algorithms, schemas and historical policy files are unchanged. The lock is updated only together with a reviewed CI change.

Run with Python 3.12 and the installed Trends product, exact frozen PDF and a clean pinned DevPolicy checkout:
```sh
python -B development_policy/run.py --devpolicy ../devpolicy --output /tmp/trends-policy-evidence --trusted
```

The CI runs the DevPolicy self-tests, frozen-fixture product regression and current static architecture checks. It records actual case IDs, check results, context hashes and a fail-closed G5 decision with no accepted criteria. Successful workflow execution is not acceptance. Reader/corpus regressions and legacy meta checks are deliberately not replaced by this limited integration; the vulnerable historical pypdf pin is not installed here. No default feature, scientific accuracy, release or RI closure is approved. No independent review has occurred.

The reference checkout is Trends main 1a7cd01d3d8fcc9b5215af28538014fc01905a24; the product research branch is not merged here. The 193 product test count is the imported baseline, not a claim of exact independent case approval. Historical code remains until equivalence and review justify retiring it. A failure blocks this candidate scope; no force-push or bypass.
