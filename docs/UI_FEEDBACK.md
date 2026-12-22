# Public UI feedback collection

`python -m collection.ui_feedback --repo owner/repo --max-pages 2 --per-page 50 --out receipts.json`

Or curate individual issue URLs with repeatable `--issue https://github.com/owner/repo/issues/123`.
Only explicitly selected repositories confirmed public by the GitHub API are read;
GitHub may return PRs among issues, which are excluded. The request budget defaults
to 60. An optional `TRENDS_GITHUB_TOKEN` is used only on the official API host.
HTTP 403/429 stops the batch and produces partial results. Output is created
exclusively; partial batches have a nonzero exit code.

Receipts carry canonical source identity, content and normalized-text SHA-256,
issue state, collection timestamp, lexical triage tags and screening flags.
The raw title/body, authors, comments and images are not retained. Exact normalized
duplicates are marked; paraphrases are not automatically merged. Closed does not
mean fixed. Invalid, duplicate and not-planned flags are screening cues, not truth.
The API may be injected for reproducible tests or connector-fed runs.

A separate interpretation stage must map a source-linked report into explicit
context conditions, reported observation, expected observation, and rationale.
Trends does not learn from feedback or assert that an issue was reproduced.
FrontReviewer screens these declared mappings against the active Principia rule
roster; candidates remain unactivated until independently supported and verified.
No private application fixtures belong in this public module.
