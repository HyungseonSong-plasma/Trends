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

## Stratified search (0.2)

Instead of manually listing exact issue URLs, provide an explicit search plan:

```json
[
  {"repository": "owner/repo", "terms": ["focus", "keyboard"], "quota": 10},
  {"repository": "owner/repo", "terms": ["validation"], "quota": 10}
]
```

`python -m collection.ui_feedback_search --plan search_plan.json --out receipts.json --max-records 200`

Each facet is a bounded ranked first page on GitHub's issue search API.
Repositories are confirmed public first; query terms are literal and cannot
inject additional qualifiers. Results are processed in round-robin facet order,
with global and per-repository caps, duplicate source attribution, and explicit
partial results under request budget/rate limits. This is a nonrandom sample,
not representative prevalence or exhaustive collection. The optional
`on_report(item, receipt)` callback receives eligible text transiently, enabling
a separate interpreter without saving user text in the receipt. Adapter output
must not be treated as validated observation.
