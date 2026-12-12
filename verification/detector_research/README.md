# Expanded detector re-search (Z-D2)

Run `python -B -m verification.detector_research.runner local_corpus --workers 2 --output /tmp/detector-research.json`.

All 5004 frozen detector settings generate proposals independently of reference geometry. Each is evaluated with both frozen Y anchors and both gates. Protected S4 and anchor hypotheses remain intact. 20016 trials; all retain anchor matches. Bottom-up #1443 with native label gate improves both anchors by one TP with no FP increase. Maximum recall configuration #4806 adds two TP and five FP to Y560. Diagnostic stage maxima across configurations are not a joint oracle or proof of causal exclusion. Full trial rows and selected source traces are in CI artifact. Exposed development drafts only; no holdout, ML or product promotion.
