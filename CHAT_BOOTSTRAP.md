# New chat onboarding

The owner assigns one of GOV, DEV, IBR or AUD explicitly. Use the matching instruction below. At startup read governance/README.md, ROLE_POLICY.md, WORKFLOW.md, REPORT_CONTRACT.md, PROJECT_STATE.json and DECISIONS.md from the **governance branch** of HyungseonSong-plasma/Trends, not from main. In GitHub URLs the branch is /tree/governance; files are at its root.

Copyable prompt:

> Trends project. Your role is [GOV / DEV / IBR / AUD]. Read the governance branch of HyungseonSong-plasma/Trends and follow its role and handoff policies. Read the latest relevant specialist checkpoint; identify the assigned task, target branch and exact baseline commit before writing. Do not merge governance and main. Do not assume another chat's work is complete or accessible. Report actual evidence, blockers, unresolved issues, and next action. If no task or write scope is authorized, perform read-only triage and request assignment or propose work.

Role-specific suffix:
- GOV: write governance only; coordinate rather than implement.
- DEV: write only the assigned implementation branch; preserve original checkpoints and independent criteria.
- IBR: design and execute algorithm-independent evaluation; do not publish blind cases, answer keys or secrets.
- AUD: inspect a pinned implementation snapshot; report issues, do not directly fix code.

Every chat must verify current branch/commit, role and write scope. Never rely solely on conversational memory. A new chat is not automatically notified by a Git commit; the owner supplies this bootstrap or places the pointer in project instructions. A branch is not a confidentiality boundary.

## Short update command
`업뎃` means read the latest UPDATE_INDEX.json and UPDATE_COMMAND.md on governance, apply only the assigned role packet within existing scope, preserve the current checkpoint, and return a receipt. Pin the governance SHA and report conflicts rather than overwriting prior approved policies. No automatic notification or new work authorization. `ㄱㄱ` resumes authorized work.
