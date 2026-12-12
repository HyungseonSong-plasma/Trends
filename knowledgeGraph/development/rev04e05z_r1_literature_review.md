# Literature-driven mathematical layout reconstruction (REV-04E-05Z-R1)

## Decision
Pause blind parameter sweeps and D5 classification. G1 first out-of-development evidence: D3 166/172 (96.51%), D4 149/172 (86.63%); unnumbered D4 9/23. Main G1 evidence integrated at 820de9148ba0eafb3acf405ce6c3a78406d826b2. These are draft localization metrics, not final extraction or scientific accuracy.

## Research synthesis
- **R01 (2011) Towards Reverse Engineering of PDF Documents.** https://dml.cz/handle/10338.dmlcz/702603 — Uses font/symbol/spacing, projection cuts, parse-based text/math separation, display grouping and detached tag identification; discusses failure of line-first segmentation on figures, overlapping lines, and multi-line mathematics. Transfer: Native glyph/run graph and document-local spacing; retain uncertain alternative groupings; tag separate. Access: FULL_TEXT_AND_PAGE_IMAGES.
- **R02 (2012) MaxTract: Converting PDF to LaTeX, MathML and Text.** https://doi.org/10.1007/978-3-642-31374-5_29 — Character/font features and linear grammar for spatial relationships and parse representation. Transfer: Separate layout graph from expression grammar and AST; no claim of semantic equivalence. Access: ABSTRACT.
- **R03 (2014) Mathematical formula identification and performance evaluation in PDF documents.** https://doi.org/10.1007/s10032-013-0216-1 — PDF-native identification, heuristics and ML, preprocessing/postprocessing for isolated and embedded formulas. Transfer: Locate boundaries and separate isolated/embedded categories; obtain full method before reproducing. Access: ABSTRACT.
- **R04 (2021) A Math Formula Extraction and Evaluation Framework for PDF Documents.** https://www.cs.rit.edu/~rlaz/files/ICDAR2021_MathSeer_Pipeline.pdf — Native symbol extraction, image detector and graph structure parser separated; Symbol Layout Tree output. Transfer: Architecture only; no adoption of trained detector or parser. Preserve symbol identities and explicit spatial edges. Access: FULL_TEXT_AND_PAGE_IMAGE.
- **R05 (2024) Mathematical formula detection in document images: A new dataset and a new approach.** https://www.sciencedirect.com/science/article/pii/S0031320323009093 — Formula entity detection and relation extraction; display formula lines, equation numbers, inline entities, next-line and reference-number links; avoids artificial empty-space union boxes. Transfer: Typed logical formula graph; do not import CNN/transformer methods or assume same accuracy. Access: ABSTRACT_AND_PUBLIC_DATASET_README.
- **R06 (2025) Benchmarking Document Parsers on Mathematical Formula Extraction from PDFs.** https://arxiv.org/abs/2512.09874 — Controlled LaTeX-generated PDF with known source and semantic assessment; over 2000 formulas in 100 synthetic documents. Transfer: Use controlled fixtures and exact source provenance; no LLM scoring as ground truth. Access: ABSTRACT_AND_REPOSITORY_README.
- **R07 (2012) Performance Evaluation of Mathematical Formula Identification.** https://doi.org/10.1109/DAS.2012.68 — Area-based and symbol-based evaluation, typed localization errors. Transfer: Split/merge/missing/extra, glyph coverage and boundary evaluation. Access: ABSTRACT_AND_PUBLIC_EXCERPT.

## Proposed architecture
Native PDF evidence → glyph/run inventory → document-local layout statistics → typed spatial relation graph → logical formula line/body and separate label entities → competing formula block hypotheses → conservative classification → structural reconstruction (layout tree then semantic AST). No original ownership mutation. D3 remains fallback, not a final positive label. Spatial relations are hypotheses, not mathematical semantics.

## Work and evaluation
### R1A — Root-cause audit
Replay immutable G1 and inspect six D3 and seventeen further D4 losses by source glyphs and actual gate counterfactuals; distinguish missed glyph, inappropriate line partition, boundary/label convention, gating, and annotation uncertainty. Preserve frozen historical labels; version corrections separately and report both.

### R1B — Native layout primitive inventory
Verified glyph reference, Unicode, origin, bbox, span font and size; audit text flags and clipping, vector stroke evidence with independently pinned provenance (not fabricated bars); body font/baseline/spacing statistics estimated locally; no semantic ownership changes.

### R1C — Mathematical spatial relation graph
Segment native runs at geometry and font transitions, detect same-baseline adjacency, superscript/subscript, fraction, radical, delimiter pairing, aligned rows and optional tag association. Distinguish entity and relation hypotheses; label-independent candidate generation, reaction-arrow and definition evidence. Preserve competing edges; abstain on ambiguous relations. D3 fallback remains available.

### R1D — Public benchmark acquisition and controlled fixtures
First check official Marmot Math download/license (400 born-digital pages, 1575 isolated and 7907 embedded; public research-purpose description but file availability unverified). Alternatives IBEM https://zenodo.org/records/4757865 (verify file types/rights), DocLayNet v1.2 https://huggingface.co/datasets/docling-project/DocLayNet-v1.2 (native PDF, layout boxes), ArxivFormula (relations and page images, native PDF mapping/license to verify). Select deterministic document-level development and untouched test splits before inference; exclude all overlap/derivative arXiv IDs and hashes. Synthetic fixtures vary fonts, baseline, columns, spacing, label positions, unnumbered definitions, reaction lines, split/multi-line structures; exact generated geometry and symbol membership, no LLM-as-judge.

### R1E — Evaluation and adoption gates
Report candidate recall and burden, body-only and legacy label-inclusive IoU (0.5 and 0.75 separately), glyph completeness and contamination where gold membership available, entity/relationship P/R, split/merge error counts, timing. No aggregate reliability score; no final precision until classification. Compare fixed D3/D4 and ablate one mechanism at a time, no thousands of arbitrary settings. G1 is now exposed; explicitly designate development before tuning, leave P008/P009 untouched and freeze new public test. 100% development goal, no guaranteed generalization.

## Limitations
Research/implementation design only. No public benchmark downloaded, no new detector run, no measured gain. The exact G1 miss causes remain hypotheses until source audit. Full-text access for some cited studies was unavailable; do not claim exact replication. Independent review waiver is for integration only.
