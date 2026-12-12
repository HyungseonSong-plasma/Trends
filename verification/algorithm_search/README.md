# Development-only randomized algorithm search

Run from the repository root with the product dependency installed and the seven pinned PDFs in a disjoint directory:
`python -B -m verification.algorithm_search.runner local_corpus --output /tmp/algorithm-search.json --workers 2`.

The immutable plan defines 256 distinct stratified random configurations over three graph seed families. Source preparation checks the frozen PDF/source hashes and reconstructs the S4 baseline once. Worker initialization receives compact native geometry and membership, not raw PDF data. References are supplied only to the evaluator, not the generator. No persistent PDF/text cache, new runtime dependency, or production change. Discovery localization is not source fidelity or acceptance. The safe-additive path rejects overlap with all prior hypotheses; strict replacement/multi-object consolidation is a later experiment. The exposed two-paper check is not a fresh holdout. Do not select on it or promote a winner automatically. Graph pair counts are a deterministic cost proxy; elapsed time is measured separately. Pareto shortlist is based on discovery TP/FP/pair evaluations only.
