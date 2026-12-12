# Recall-first hypotheses (Z-D3)

Run `python -B -m verification.recall_first.runner local_corpus --workers 2 --output /tmp/recall-first.json`.

Unclassified glyph-linked hypotheses may overlap, include blocked context or conflict with prior protected objects. No source ownership mutation. The 69 exposed draft reference groups are measured by independent coverage and maximum-cardinality IoU>=0.5 matching, not final classification. Line-only 67546 hypotheses achieve 69/69; full pool 837829 achieves the same. Glyph windows are not required for this draft scope. Next: line-only rule screening, then separate conflict resolution and classification. No holdout or product promotion.
