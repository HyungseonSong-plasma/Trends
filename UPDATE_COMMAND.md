# UPDATE command — owner-authorized manual synchronization

Release UPD-001 | 2026-12-14 KST | Effective for manual synchronization only. GOV-001 remains authoritative. TCHP v0.1/REV02 is research only; no production task ledger, automated delivery, or new assignments are activated.

## Command semantics
- `업뎃`: synchronise operating instructions and role-specific work state; do not start an unrelated task, overwrite or reset a checkpoint, change acceptance criteria retroactively, or merge governance.
- `ㄱㄱ`: continue authorized work after checking applicable operating policy and checkpoint. This is not authorization to expand scope.
- Read `UPDATE_INDEX.json` from governance and pin the governance head SHA for the duration of the read. Read ROLE_POLICY, REPORT_CONTRACT and only the relevant role packet (GOV can read all). If inaccessible, report BLOCKED and do not invent an update. If role uncertain, ask the owner, do not infer permissions.
- Compare the release ID with the last locally acknowledged update; never assume another chat's acknowledgement belongs to this session. Same release may be rechecked; no duplicate implementation or reset. Check newest authorized checkpoint on the existing role branch, not governance. Preserve all originals and in-progress work. Only record references or update explicitly authorized role-owned operating/checkpoint metadata; never edit product code, tests, or audit conclusions merely due to this command.
- Classify each relevant instruction APPLIED (actual evidence), ACKNOWLEDGED (understood only), ALREADY_APPLIED (evidence), CONFLICT (preserve prior policy, escalate), BLOCKED, or NOT_APPLICABLE. Report pending actions rather than silently implementing them. Existing approved specialist policy is preserved unless expressly superseded by OWNER.
- Return a concise Korean receipt using the fields below. When an existing authorized role-owned report or checkpoint permits, save a sanitized receipt there and return its exact commit/path. If no durable write scope is available, return receipt in chat and ask owner to relay it; GOV must not claim it has received another chat's receipt until actually read. GOV may use a designated shared issue for sanitized receipts if explicitly provided; do not publish restricted information or create tasks/issues merely from this command.
- Repeated release acknowledgement is idempotent. A new chat must still verify its own context and branch. No auto-notification, automatic cross-chat execution, or actual access isolation is implied.

## Receipt (machine-readable fields; plain text or JSON accepted)
update_id, governance_sha, role, checkpoint_ref (repo/branch/full commit/path or UNKNOWN), current_work (task IDs or UNKNOWN; distinguish planned vs executed), applied_items (ID/status/evidence), open_conflicts, blockers, next_action, receipt_ref (or CHAT_ONLY). Report source SHA for claims, never private test answers, secrets or confidential details. No fabricated PASS or percentages. This receipt does not authorize code changes, verification, release, or close tasks.

## Current release
Read UPDATE_INDEX.json and the appropriate role packet. Acknowledge only relevant items. Research notes are informative, not executable.

## Receipt routing (UPD-001)
The designated shared receipt channel is [GitHub Issue #23](https://github.com/HyungseonSong-plasma/Trends/issues/23). On `업뎃`, after checking the applicable packet, post a sanitized receipt comment here and report the comment URL in chat. Check existing receipts first; link unchanged receipt instead of duplicate posting, and add a new correction when status changes. Never disclose restricted content. If writing is unavailable, report CHAT_ONLY with the actual receipt so OWNER can relay it. GOV checks actual comments, evidence references and policy alignment; self-reported APPLIED is not independently VERIFIED. No change to release packet content or task authority.

## Active amendments and partial blockage
Read all applicable required amendments listed in UPDATE_INDEX.json at the same pinned governance SHA before processing. UPD-001-R1 clarifies that authorized read-only discovery/retrieval, hash and static manifest checks are permitted; new execution/evaluation is not part of manual sync. Report instruction receipt independently from artifact access/completeness and evaluation. Continue unrelated authorized items if an artifact is blocked. Include amendment_id, blocker IDs, evidence and remaining reason in Issue #23 receipt. Do not bypass permissions or independent validation gates.
