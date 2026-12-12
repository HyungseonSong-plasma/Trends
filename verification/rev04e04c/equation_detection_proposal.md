# REV-04E-05 — equation detection design proposal (not approved)

Observed source/seed gaps in E04C: 20/21 unmatched references have intersecting raw text without an equation seed; one candidate intersects but IoU 0.360773. Treat these as diagnostic development observations, not adjudicated causes.

## Proposed architecture
1. Native line/fragment evidence: retain raw block identity and native glyph references; derive candidate features at line/fragment level, without overwriting semantic labels or existing evidence.
2. Label association: distinguish isolated equation label from body; preserve literal label and parse numbered variants including suffix/star; consider spatial relationship and same-column alignment rather than requiring label to be last in whole raw block.
3. Body candidate: recognize unnumbered displayed math from combined geometry and mathematical evidence, not simply any math marker. Separate prose, inline math, table cells, figure labels, reaction lists and bibliography as negative controls.
4. Multi-line grouping: associate vertically aligned and horizontally fragmented parts, avoid joining across columns/objects, preserve competing hypotheses and unresolved provenance. Grouping not limited to one pair of adjacent raw blocks. Preserve reference location and per-glyph identity, no AST inference.
5. Projection: keep existing proven extraction path available; version any output changes with reviewed delta. Test exact unchanged outputs for unaffected source and object kinds; no blanket requirement to match old incorrect equation counts. Verify E01 integrity and E02 one-pass snapshot, E03 geometry behavior.
6. Verification: freeze synthetic positive/negative fixtures and reviewed source annotation before tuning. Measure per-type localization at existing IoU 0.5, precision and recall separately, per-case outcomes including split/merge, candidate count, abstention and source preservation. No numeric release threshold invented. Assess regression and resource effects separately. Fresh holdout only after design freeze.

## Dependencies and blockers
E04 adjudication pending: 55 draft objects and 63 scopes, including negative scopes. Use source-only reviewer_packet and correction proposal; external identity/independence and adjudication must be established separately. Full 170-page coverage not yet available. This proposal is not a product modification, a ground-truth approval or an authorization to tune to unreviewed draft boxes. Review the specification with the user before changing acceptance criteria. No full G5 approval.
