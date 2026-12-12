# Source-safe ensemble search (X)

Run `python -B -m verification.ensemble_search.runner local_corpus --workers 2 --output /tmp/ensemble-search.json`.

The frozen pool contains 11 W train safe-additive Pareto settings. All 32 W representatives replay on both exposed splits. Each individual detector is evaluated once per page, and only independently safe additions are cached. Exact or directional containment80 support counts one vote per family; containment requires the same source label line and at least 80% glyph membership. Conflict selection abstains or requires strict vote dominance or strict containment with at least equal votes. No new union, source mutation or S4 replacement. Reference geometry is used only in evaluation. The full artifact records all 6959 trials and selected source membership/voter traces. The train-only Pareto front has three vectors; check papers are exposed, not a holdout. No product adoption.
