# Development-only randomized algorithm search

Run from the repository root with the product dependency installed and the seven pinned PDFs in a disjoint directory:
`python -B -m verification.algorithm_search.runner local_corpus --output /tmp/algorithm-search.json --workers 2`.

The immutable plan defines 256 distinct stratified random configurations over three graph seed families. Source preparation checks the frozen PDF/source hashes and reconstructs the S4 baseline once. Worker initialization receives compact native geometry and membership, not raw PDF data. References are supplied only to the evaluator, not the generator. No persistent PDF/text cache, new runtime dependency, or production change. Discovery localization is not source fidelity or acceptance. The safe-additive path rejects overlap with all prior hypotheses; strict replacement/multi-object consolidation is a later experiment. The exposed two-paper check is not a fresh holdout. Do not select on it or promote a winner automatically. Graph pair counts are a deterministic cost proxy; elapsed time is measured separately. Pareto shortlist is based on discovery TP/FP/pair evaluations only.

## Conditional exhaustive search (U)

`python -B -m verification.algorithm_search.exhaustive local_corpus --workers 2 --output /tmp/exhaustive-search.json`

The frozen U registry enumerates 3,456 graph and 432 density configurations. Each family has independent active parameters. Discovery and zero-loss additive Pareto fronts are selected separately using train TP/FP, with pair evaluations and canonical ID as tie-breakers. Pair counts do not represent all algorithm cost. All six T representatives replay exactly. The density method is a custom DBSCAN variant using normalized dissimilarities, conservative ambiguous-border abstention and source-context checks, not a third-party library. The exposed check papers are not a fresh holdout. Do not promote any candidate automatically.

## Layout clustering (V)

`python -B -m verification.algorithm_search.exhaustive local_corpus --revision V --workers 2 --output /tmp/layout-search.json`

V adds 432 deterministic agglomerative configurations (single, complete and size-weighted average linkage) and 324 recursive line-projection XY-cut configurations. All 4,644 combinations use the same prepared source features and train/check split; T and U representative results replay. Distances are line-height-normalized dissimilarities, not necessarily mathematical metrics. XY-cut partitions eligible body lines rather than page pixels. Both share conservative label attachment and context/glyph constraints. The work counter differs by algorithm and is not a cross-family CPU measure. No scientific/holdout acceptance or runtime promotion.

## Native mathematical relations (W)

`python -B -m verification.algorithm_search.exhaustive local_corpus --revision W --workers 2 --output /tmp/math-structure-search.json`

W adds 360 serialized parameter settings, coarse native glyph roles, source coordinates/origin and typed line-relation hypotheses. The baseline profile retains 48 redundant vertical-gap settings; the frozen search is not claimed to be behaviorally unique. The selected structural candidate adds no matched equations and eight false positives. Do not adopt it. Source-reference traces record hypotheses, not correct mathematical parses. Fraction detection requires a dedicated native bar run; vector drawings, within-line parsing, delimiter type matching and AST construction are not implemented. No true holdout or scientific acceptance.
