# Handoff report contract

Every specialist handoff includes:
- Task ID, role, status (PROPOSED / ASSIGNED / IN_PROGRESS / BLOCKED / SUBMITTED / VERIFIED / CLOSED), and timestamp with time zone.
- Repository, input branch and full baseline SHA, output branch and full output SHA (or NOT_COMMITTED), exact subject SHA for evaluation.
- Scope, actions actually performed, changed files or evidence links, checkpoint location, tests executed and results (PASS / FAIL / UNKNOWN / NOT_EVALUATED / NOT_APPLICABLE).
- For evaluation: benchmark/spec version, dataset identity and sampling scope where disclosure is permitted, unique case count, run count, metric definitions, denominator, baseline comparison and limitations.
- For audit: issue ID, severity, file/line at subject SHA, reproducible evidence, proposed remediation and independent closure criteria.
- Open issues, dependencies, decisions needed, next task; distinguish observation from inference. Never disclose restricted material in public reports.

Progress metrics: separately report accepted planned work / approved scope, test pass rate, unique case coverage, cumulative execution count, performance delta and release gate status. A completion percentage is bounded 0–100% with a stated denominator and scope version; extra work changes the scope explicitly rather than producing >100% completion. Unknown denominators are N/A. Never infer actual progress from the number of chat turns or branches.

Governance records cite source links and exact SHAs. A handoff is not equivalent to independent approval. Do not fabricate test counts, status, or verification.
