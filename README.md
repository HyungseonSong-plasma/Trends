# Trends Project Governance

Status: ACTIVE | Policy revision: GOV-001 | Effective: 2026-12-14 (KST)

This branch is the independent operational control plane of Trends. It contains governance records only, not application code, benchmark cases, answer keys, datasets, binaries or development checkpoints.

**Never merge, rebase, squash or cherry-pick this branch into main or a development branch; never merge main into this branch.** Read development refs without changing them. Preserve main and all pre-existing branches. This repository is public; never store confidential data or blind-test content here. The branch is policy-isolated, not an access-control boundary.

Start a new chat with [CHAT_BOOTSTRAP.md](CHAT_BOOTSTRAP.md) and the appropriate role in [ROLE_POLICY.md](ROLE_POLICY.md). Follow [WORKFLOW.md](WORKFLOW.md) and [REPORT_CONTRACT.md](REPORT_CONTRACT.md). See [PROJECT_STATE.json](PROJECT_STATE.json) for the initial state and [DECISIONS.md](DECISIONS.md) for the decision log.

Only the governance role writes governance records; specialists communicate findings via role-owned branches or handoff reports. The project owner retains final authority. This policy does not automatically bind new chats: supply the branch and role explicitly, or add a short pointer to project instructions.

## Manual role updates
When OWNER enters `업뎃`, read [UPDATE_INDEX.json](UPDATE_INDEX.json) and [UPDATE_COMMAND.md](UPDATE_COMMAND.md), then the applicable role packet. This is a manual pull/receipt workflow, not TCHP production adoption.
