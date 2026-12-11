# REV-04D — Scientific object integration (first implementation slice)

Baseline: 082ab4d2b0fee7037d48c80c7b32653b7a747fbf / roadmap v1.17.
This is a scoped implementation, not REV-04 closure.

## Design and acceptance criteria

- Invoke existing Equation, Table and Figure extractors against exactly the same document, raw pages, configuration and Evidence. Do not reopen PDFs or change legacy data, extraction semantics, statuses or versioned contracts.
- Return immutable typed collections, run IDs and the SHA-256 of the exact evidence manifest. The manifest binds the page-record hashes. Preserve each extractor's local provenance and order.
- Identify cross-kind reuse of explicit raw-block and native-glyph references by page and reference namespace. List every participating object once, using its kind and zero-based index in the returned collection. Sort output deterministically. Report overlap, not exclusive ownership or a semantic error: legitimate nested content may share references.
- Table unassigned glyphs and figure caption continuation options are not direct source claims; exclude them from the overlap index. They remain in the original typed objects. No automatic merging, deduplication of objects, status promotion or interpretation.
- Reject duplicate input page numbers; otherwise propagate existing extractor failures rather than returning a partial result. A manifest digest is snapshot identity, not an authenticity signature.
- Verify equality to individual extractor outputs, input immutability, repeat equality, reference namespaces and page isolation, shared claims, missing or ambiguous statuses and evidence-tamper rejection using synthetic fixtures. Run full existing product regression separately. Corpus reference check must compare all three typed outputs and report cross-kind overlaps without article text.

No accepted fresh holdout, external adjudication, resource budget or DB/CLI contract change in this slice. Repeated verification in the three existing extractors is deliberate to avoid bypassing existing guards; measure cost before refactoring. REV-04 remains NEXT; RI15/24/25/26/28/30/33/34/35 remain open.
