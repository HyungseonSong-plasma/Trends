# Recall-preserving screening (Z-D4)

`python -B -m verification.recall_screening.runner local_corpus --output /tmp/recall-screening.json`

Screen the exact D3 line-only inventory with 960 finite source-native gate combinations. Cache reference IoU edges only in the evaluator; screening uses source features exclusively. Replay frozen matcher unfiltered and selected. #869 retains 6068 of 67546 candidates and all 69 draft matches; 48 settings preserve full coverage. This is an exposed candidate-screening experiment, not final classification. Retain source ownership and fallback hypotheses; no runtime or ML adoption or holdout access.
