# DEV checkpoint — FIX119–124 R01

Status: DEVELOPMENT_CHECKPOINT_RECORDED / PRODUCT_PROMOTION_PENDING.
Owner explicitly requested main integration on 2026-12-14. This advisory record is not a product release, independent acceptance, or governance merge.

## Provenance
- Main integration base: `edaa2f09496bad2677429986d2f8ae7ed0b821df` (QA Baseline R01).
- Historical DEV report: `2ee2a8f80edcc6641063b397815404e855181e8b` (FIX103, not FIX124 source identity). Historical branch diverges from main (559 ahead, 9 behind at integration inspection); do not merge wholesale.
- Governance policy reference: `855c5591d991ab7be1ddff57e63790749e40cd01` (reference only).
- [FIX118 DEV receipt](https://github.com/HyungseonSong-plasma/Trends/issues/23#issuecomment-7691941945)
- [FIX119–124 DEV receipt](https://github.com/HyungseonSong-plasma/Trends/issues/23#issuecomment-7692154297)
- [IBR R38 report](https://github.com/HyungseonSong-plasma/Trends/blob/990009d1bf4fde0aff8114233f1340ebc27a2150/verification/independent_benchmark/handoff_r38.json)

## Artifact pins (authorized project channel only)
| Artifact | Bytes | SHA256 | Direct manifest verified locally at intake |
|---|---:|---|---:|
| trends_fix119_124_role_ast_runtime.zip | 191700 | f39c9bb6d1cb99152d69c7789a837c73e47b92ad800556e529eeb82644d6c61c | 93/93 |
| trends_fix119_124_role_ast_evidence.zip | 302352 | f989d6fc15478888b1ac4abbfe6a173e26bdf2b4be1bbd93a9b75033a1ccbec2 | 144/144 |

Runtime manifest SHA256: `1ce9241768db83cf1f5dae41e2900e523e8d745e6530a9cc1c96dd674dfbacf7`. Evidence manifest SHA256: `5400256c3f226f22a24b34f8b6f0b6e37a80b2085d68fc5d499bbc09933dc99d`. Result JSON SHA256: `65bfff1f0cdb1548970ed157deb0c3d06d1e20da560cea114ecb0a912d9c3fbd`. CRC and exact member roster checked, no duplicate entries. This verifies archive bytes, not original workspace equivalence or permission to publish contents. Runtime source, evidence, PDFs, labels and private locators are not copied into main. Candidate entrypoint within archive: src/fresh_role_ast_review.py; existing main CLI unchanged.

## Development checkpoint
FIX107–112: Unicode recovery evidence, CID-CFF geometry, hierarchy, conflict review, integration. FIX113–118: alignment, operator hypotheses, partial AST, uncertainty, equivalent optimization, consolidated review. FIX119–124: restricted semantic role/AST candidates (one shared experimental module). Six planned implementation steps performed; not six independently shipped revisions. Parent output unchanged in reported scoped regression.

| Producer development metric | Result |
|---|---:|
| Predeclared target AST exact-only | 8/11 |
| Target abstentions | 3/11 |
| Wrong complete among emitted target candidates | 0/8 |
| Complete candidates on outside-target controls | 0/2 |
| Prior output hash matches | 64/64 |
| New full repeat output matches | 16/16 |
| Role review repeat documents | 5/5 |
| Unique unit methods / CLI negative controls | 25/25; 5/5 |
| Fresh full runs / main page processings | 6; 127 |

All above are previous DEV reported results, not new executions at main integration. ROOT 2/2, simple FRAC 1/1, nested 2/2, INTEGRAL 1/1, SUM 0/1, SUB/SUP 0/2, linear 2/2. No performance claim for whole product.

## Separate IBR R38 evidence
Archived exposed data, same-author references, no fresh inference or blind holdout. Exact-any complete AST:
| Cohort | Exact-any | Caveat |
|---|---:|---|
| R11 mapped | 4/45 | all-alternatives-exact 0/45 |
| R11 removed mapping | 0/45 | no complete candidate |
| R12 normal | 11/15 | exposed control |
| R12 corrupted | 9/15 | 2 wrong-only pages among 11 complete pages |
| R12 removed mapping | 0/15 | no complete candidate |
| R12 classic | NOT_EVALUATED | 15/15 unsupported |
| R12 budget | NOT_EVALUATED | 15/15 unsupported |
| Producer DEV13 target subset | 8/11 | same-author development targets |

Official IBR, holdout, semantic admission and whole-product accuracy: NOT_EVALUATED. These cohorts are not pooled; variants are not independent.

## Product integration gate
Maintain existing main and QA baseline. No product source or CI changes in this integration. B03 original workspace identity, portable dependency lock, approved interface and separation remain incomplete. B04 independent reviewer, exposure inventory, custody and CI remain pending. Reconcile QA Baseline R01 and exact-subject audit findings (including proposed HC-10) with current candidate; no finding is closed by this record. Before enabling experimental AST in product: authorize source disclosure, reconcile paths and original provenance against main, prepare a scoped source-only PR, verify dependency closure and confinement, run existing product/QA checks and independent evaluation under unchanged criteria. Do not promote a review candidate as semantic truth.

Next DEV proposals: FIX125 script geometry; FIX126 SUM operands; FIX127 segmentation; FIX128 grammar; FIX129 font/mapping robustness; FIX130 generalization. Not a new role assignment or acceptance rule.
