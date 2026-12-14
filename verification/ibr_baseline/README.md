# IBR baseline R01 — ordered-role AST evaluator regression

Source: IBR-HANDOFF-R38, report commit 990009d1bf4fde0aff8114233f1340ebc27a2150 ([report](https://github.com/HyungseonSong-plasma/Trends/blob/990009d1bf4fde0aff8114233f1340ebc27a2150/verification/independent_benchmark/handoff_r38.json)).
The two Python sources are byte-identical to the R38 archive members; the archive SHA-256 was verified during integration:
75e5b284a9273c2cecef74800ed7539600c9f7518b29c3c0d9e88868c2026bc2.

- evaluate.py SHA-256: f9b8d4ad2da41ec1fb63f00b2365a6e69454e35240c2d7a4db7585667f6ee6
- test_eval.py SHA-256: 5cf770e4faef92fb41e1ba1f987c19f062b505283a3fa6eedd18d11826beb006

## Default local test
From repository root with Python 3.11 or later:
```sh
python -B verification/ibr_baseline/test_eval.py -v
python -B -O verification/ibr_baseline/test_eval.py -v
python -B -OO verification/ibr_baseline/test_eval.py -v
```
No third-party dependencies or data downloads. Ten distinct synthetic evaluator tests cover ordered structure, operand swapping, grouping, nested edges, shared glyphs, invalid arity, missing references, unsupported parent, unresolved output and alternative ambiguity. All ten passed in each mode in the integration session (30 executions, 10 unique cases). Source files are preserved unchanged; the evaluator's archived-dataset CLI needs separately authorized R38 inputs and is not part of this default suite.

## Scope and restrictions
This is a DEVELOPMENT_ONLY evaluator self-regression suite, not the product algorithm evaluation, official IBR, real-paper accuracy, semantic admission, or a release/holdout test. The R38 project-only archive, PDF inputs, reference datasets, candidate runtime and outputs are not included in this public repository change. Neither a passing unit test nor candidate alternative coverage proves correct extraction. Existing product and acquisition tests remain unchanged. No thresholds are relaxed. Changes to evaluator semantics or test oracle require versioned IBR review, and DEV may not tune the oracle to candidate output.

Next: IBR prepares a self-contained, authorized development fixture/adapter suite and baseline-versus-candidate harness with frozen prospective criteria, exact runtime and separate evaluation, before further integration. Independent evaluation, exposure inventory, reviewer/custody and official acceptance remain NOT_EVALUATED. Do not mark CI as passed without the actual workflow result.
