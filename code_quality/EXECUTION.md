# CQ-REV-03 quickstart

Use the quality directory as a separate tool root, not an installed product module. Python 3.11+, standard library only. Prepare an explicit target copy including test fixtures and verification modules. Spec directory is disjoint from target and output; use `specifications/execution` or your own frozen specification. Only trusted source and fixtures. This is not a sandbox.

```sh
python -B execution.py run --target /path/to/target --spec /path/to/spec --output /path/to/new_run --trusted-target
python -B execution.py assess --target /path/to/target --spec /path/to/spec --output /path/to/new_run --expected-sha256 <externally-recorded-run-sha256>
python -B -m unittest discover -s tests -v
```

`--mode modules --names verification.test_reader_candidate ...` selects explicit modules. A run creates `run.json`, `stdout.log`, `stderr.log` and prints record SHA-256; retain that pin in an external immutable manifest. Assessment prints status and impact without rewriting evidence. `VALID` is tracked-input identity only, not a PASS guarantee. New runner uses conservative suite rerun on any changed input. See CQ_REV03_DESIGN.md and CQ_REV03_REVIEW.md for scope and limitations. To recreate historical product tests, supply the exact regression PDF from the corpus manifest at the content-addressed sample_workspace path; do not download arbitrary PDFs for trusted candidate evaluation.
