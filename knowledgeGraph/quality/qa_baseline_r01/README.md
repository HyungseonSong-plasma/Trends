# QA Baseline R01
This is the first HCA-to-main advisory integration, paired with default CI execution of the **existing** CQ inspector/gate self-tests. CQ-REV-05A–E and DevPolicy were already ancestors of main; do not merge the historic branches again. The original fixed-count historical CQ controller remains unchanged.

## Default QA check
From repository root with Python 3.11:
```sh
PYTHONPATH=code_quality python -B -m unittest discover -s code_quality/tests -p 'test_*.py' -v
```
The new workflow runs this suite on pushes to main, integration branch and PRs to main. No external PDFs or untrusted input downloads, no fixed historical test count and no gate relaxation. This checks the existing QA infrastructure, not the latest HCA scanner, current product correctness or official independent acceptance. Actual gate results remain separate.

## Advisory audit handoff
See [audit_status.json](audit_status.json) for source-pinned public receipt facts. HCA-30 reports 22 unresolved issue groups, 617 review occurrences (not defect count), and 5/6 scoped tasks. Target is FIX111 experimental derivative, not main or FIX124. HC-10 is a proposed P0 integrity priority. AUD-28 repair verification remains blocked. The original HCA archive is project-channel-only and raw bytes were unavailable to GOV; scanner source, detailed register, tests and fixtures have not been copied or independently rerun. Do not invent missing details or infer issue closure from CI.

## Next integration
AUD prepares authorized self-contained scanner/test source with provenance, explicit disclosure clearance, no project-only source/fixtures or hidden answers, versioned expected outcomes and exact scope. DEV reconciles HC-10 and remaining findings on a pinned candidate; AUD verifies fixes independently. IBR owns evaluation criteria. Use existing approved gates and do not merge governance. The advisory receipt is not a new acceptance criterion or product release approval.
