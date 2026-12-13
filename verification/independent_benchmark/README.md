# Independent Benchmark Research — algorithm development handoff (R01)

Status: draft adoption policy; research artifacts, not a product or CI gate. Start here for every subsequent algorithm revision that claims PDF/formula extraction improvement. Machine-readable contract: [handoff_r01.json](handoff_r01.json). The IBR-01–06 originals are immutable checkpoints in the Trends project; their file IDs and verified SHA-256 values are pinned in the contract. This handoff is a summary, not a byte-identical replacement.

## Workflow
1. Before code changes, pin algorithm baseline, IBR version, dataset/role/label hashes, adapter and evaluator versions, metric definitions, eligible cases and acceptance criteria. Undefined acceptance criteria remain UNDEFINED. Keep the current product checkpoint intact.
2. Run existing frozen regressions and eligible DEVELOPMENT benchmarks, including paired source-equivalent PDF engine variants when available. No tuning on reserved/holdout cases. No product code imports in the reference-generation or evaluator core; adapter is an explicit boundary. No truth input to algorithm/adapter.
3. Compare baseline and candidate on identical public development fixtures and rules. Report exact counts, misses, abstentions, unknown gold, per-family and per-document scores, negative controls, and failures. Keep failed results. Never infer generalization from regression or synthetic pass rates.
4. Independent evaluation is run by a separate evaluator/custodian only after the oracle and dataset are ready. Public reserves are not automatically blind. Do not disclose protected labels, individual blind failures, or case IDs to development. Disclosed examples are reclassified DEVELOPMENT and replaced.
5. Attach a machine-readable revision report using the required fields in the handoff contract. If an independent benchmark cannot be run, record NOT_EVALUATED or BLOCKED with reason; do not invent a score or promote a product route. Existing release gates remain in force.

## Current evidence and priorities
FIX61: 665/665 local regression tests; legacy synthetic 24/24 and expanded synthetic 64/64 exact; TeX anchor detection 8/36 and exact 0/36; real-paper generalization NOT_EVALUATED. See [record](https://github.com/HyungseonSong-plasma/Trends/blob/rev04e05z-r1d46-fix61-tex-comparison/verification/rev04e05z_r1d46_fix61_local/result.json). These are historical reports, not reruns. Use the TeX encoding/geometry failure as a development diagnostic, not as blind evaluation. Existing external acquisition [record](https://github.com/HyungseonSong-plasma/Trends/commit/76dc40ea4c736dce0104fa111ca707424e542eb2) has 2,070 synthetic expressions but no verified localization gold; the public 394 reserved expressions require leakage review.
IBR-04–06 pilot: 10/10 unittest methods, including 19/19 oracle subcases; aligned abstract tuples only, same-author, no production adapter. Retrieve the original ZIP via the pinned project file ID and verify its SHA-256 before use. To rerun the pilot, extract the archive, cd into ibr_04_06_r01, then run `python -B -m unittest -v test_oracle_pilot`. Do not conflate this with actual PDF extraction accuracy.

## Pending integration
IBR-07 paired generator, IBR-08 split/contamination protocol, IBR-09 independent oracle validation, IBR-10 evaluator/adapter and report harness, IBR-11 algorithm comparison, IBR-12 independent evaluation. No hidden dataset or label is stored here. No automated CI enforcement until the evaluation contract and tool are independently validated. Existing source, tests, checkpoint branches and defaults remain unchanged.

## Adoption in ongoing branches
For active research branches based on other checkpoints, read this handoff directly by its pinned commit/PR and record its revision in the next plan; do not merge unrelated algorithm history or overwrite the prior checkpoint. Revisit the version when IBR-07–12 produce new immutable deliverables.
