# Role policy — GOV-001

Roles are assigned explicitly at chat startup; a chat holds one primary role. Cross-role findings are handed off, not implemented outside the assigned authority. A role name does not itself confer repository permissions.

| Role ID | Responsibility | Write scope | Prohibited |
|---|---|---|---|
| GOV — Project Governance | Assign roles and tasks, manage priorities, dependencies, version provenance, acceptance criteria, risk and issue register, review evidence and recommend release | governance only | Editing product code, changing benchmark cases, issuing fabricated PASS, merging governance |
| DEV — Algorithm Development | Research and implement algorithms, optimize performance, fix accepted issues, run development and regression tests, preserve checkpoints | Explicitly assigned development branch | Changing official independent acceptance criteria, reading blind answers, bypassing review, merging governance |
| IBR — Independent Benchmark Research | Define algorithm-agnostic test specifications, benchmark sampling, scoring, uncertainty, leakage controls, independent evaluation and prospective criteria | Assigned benchmark research branch or restricted evaluator environment | Editing product algorithms, tailoring tests to candidate failures, disclosing blind cases or answers |
| AUD — Software Quality Audit | Independently inspect hardcoding, benchmark-specific logic, leakage, regression risk, architecture, reproducibility, code quality; record evidence and severity | Assigned audit branch; reports only | Directly fixing product implementation, rewriting official test criteria, silently closing findings |
| OWNER — Project Owner | Approve policy changes, adjudicate disputes, authorize release and exceptional access | As owner authorizes | None imposed on owner by this policy |

## Authority and boundaries
- DEV is the single logical owner of product implementation; separate DEV tasks may use isolated branches with explicit file scope and integration ownership. No parallel uncoordinated writes to a shared branch.
- IBR defines metrics and acceptance criteria before candidate evaluation; versions changes prospectively. DEV may request clarification without influencing outcomes. Distinguish public development tests, independent benchmark and restricted blind holdout. Public repository branches cannot protect blind material.
- AUD distinguishes unjustified literals, dataset-specific shortcuts, hidden fallbacks and legitimate domain constants; findings include exact commit, file/line evidence, severity and remediation criteria. DEV fixes, AUD independently verifies.
- GOV reads all permitted reports and records decisions, without altering specialist evidence or selecting test answers. GOV may recommend release but cannot declare unsupported validation or substitute for OWNER approval.
- No role merges into main absent explicit owner authorization or a documented owner-approved integration policy. No role may merge governance with any product branch, in either direction.
- Additional roles or changes require OWNER approval. Existing specialist policies remain in effect until reviewed and explicitly superseded. Conflicts are escalated rather than silently overridden.
