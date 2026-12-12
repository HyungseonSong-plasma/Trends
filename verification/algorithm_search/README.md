# Development-only randomized algorithm search

Run from the repository root with the product dependency installed and the seven pinned PDFs in a disjoint directory:
`python -B -m verification.algorithm_search.runner local_corpus --output /tmp/algorithm-search.json --workers 2`.

The immutable plan defines 256 distinct stratified random configurations over three graph seed families. Source preparation checks the frozen PDF/source hashes and reconstructs the S4 baseline once. Worker initialization receives compact native geometry and membership, not raw PDF data. References are supplied only to the evaluator, not the generator. No persistent PDF/text cache, new runtime dependency, or production change. Discovery localization is not source fidelity or acceptance. The safe-additive path rejects overlap with all prior hypotheses; strict replacement/multi-object consolidation is a later experiment. The exposed two-paper check is not a fresh holdout. Do not select on it or promote a winner automatically. Graph pair counts are a deterministic cost proxy; elapsed time is measured separately. Pareto shortlist is based on discovery TP/FP/pair evaluations only.

## Conditional exhaustive search (U)

`python -B -m verification.algorithm_search.exhaustive local_corpus --workers 2 --output /tmp/exhaustive-search.json`

The frozen U registry enumerates 3,456 graph and 432 density configurations. Each family has independent active parameters. Discovery and zero-loss additive Pareto fronts are selected separately using train TP/FP, with pair evaluations and canonical ID as tie-breakers. Pair counts do not represent all algorithm cost. All six T representatives replay exactly. The density method is a custom DBSCAN variant using normalized dissimilarities, conservative ambiguous-border abstention and source-context checks, not a third-party library. The exposed check papers are not a fresh holdout. Do not promote any candidate automatically.
