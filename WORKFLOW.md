# Operational workflow

1. GOV creates a task record with role, goal, owner, dependencies, target branch, baseline SHA, write scope, acceptance criteria and priority. Assign unique task IDs; never invent completion.
2. Specialist reads the relevant checkpoint and pins the input revision. Parallel tasks use separate write scopes or branches; read-only audit and research may proceed concurrently.
3. Specialist works only within role scope, records a committed checkpoint and a handoff report. Preserve earlier source and artifacts. Never overwrite another role's checkpoint.
4. GOV compares reports by exact subject SHA and benchmark/spec version, tracks blockers and routes findings. DEV addresses assigned issues; AUD/IBR recheck independently. Stale results remain historical and cannot certify a changed candidate without documented impact analysis.
5. Freeze the candidate SHA before independent validation. Evaluate with versioned criteria and appropriate public/restricted datasets. Report failures and NOT_EVALUATED separately. Changes invalidate affected evidence; rerun as needed.
6. Release recommendation requires applicable development/regression evidence, independent benchmark evidence, independent audit disposition, reproduction instructions, traceable versions and no unresolved release-blocking findings. Missing evidence means NOT_EVALUATED, not PASS. OWNER approves release; GOV records it. No automated approval or merge is implied.
7. Update governance state only with verified reports. Do not merge governance into product branches or product branches into governance; transfer references and sanitized summaries only.

Benchmark independence: freeze specifications before candidate evaluation; do not fit tests to one algorithm; separate public development cases from restricted holdout; track dataset versions, leakage, repeated exposure and rotation. Neither a new Chat nor a branch in a public repo guarantees confidentiality.
