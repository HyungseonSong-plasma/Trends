# Rule-based adaptive selection (Y)

Run `python -B -m verification.adaptive_search.runner local_corpus --output /tmp/adaptive-search.json`.

Nine fixed/conditional routing policies and four candidate gates yield 972 settings. All candidate features are native source geometry, label presence, word/marker counts and exact agreement across distinct frozen families. No reference-derived features, ML model or runtime dependency. Existing S4 protected hypotheses unchanged. All 32 W and three X controls replayed. Train Pareto representatives evaluated on exposed check only; not an untouched holdout. #263 native label gate achieves 23/8/10; #560 detached-label-count routing achieves 24/10/9. The experiment precomputes all frozen members; measured search time is not production lazy-routing time. Only eight X1080 additions are available across this small reference set. No product promotion, scientific acceptance or generalization claim. Preserve complete trial and source traces in CI artifact.
