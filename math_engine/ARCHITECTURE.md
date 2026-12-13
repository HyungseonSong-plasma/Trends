# Mathematical extraction engine architecture — R1D39

Status: experimental contracts implemented; adoption blocked. Baseline R1D38 remains unchanged.

## Why change
The previous experimental path groups glyphs by baseline, builds independent relations, then rejects conflicting regions. This loses information at extraction, permits distant fragments to join, and cannot reliably interpret recursively nested structure. A reduced conflict count or exact source conservation is not layout accuracy.

## Dependency direction
`reader adapter -> PageIR -> SpatialGraph -> ParseForest -> SemanticAST -> scientific objects`.

- New `math_engine` contains engine-neutral contracts, using only the standard library.
- Reader adapters implement PageAdapter; never import a backend into these contracts.
- Verification depends on the engine, not the reverse. Existing verification prototypes stay frozen as reference implementations.
- Existing CLI, integrated parser and product default remain unchanged. No silent replacement of G01–G12. G01 own-engine target remains; MuPDF remains an explicit temporary adapter dependency where used.
- Scientific interpretation, operator evaluation, quantities and inter-equation relationships remain downstream, not in the extraction engine.

## Boundary contracts

| Stage | Input | Output | Invariant |
|---|---|---|---|
| Source adapter | PDF and page | PageIR | PDF hash, extraction snapshot, coordinate mapping, font/glyph/paint IDs; unavailable fields explicit |
| Spatial analyzer | PageIR | SpatialGraph | All source layout refs represented; relation alternatives and provenance retained |
| Layout parser | PageIR, graph, expression universe | ParseForest | Ordered slots, nested nodes, disjoint ownership per alternative, residual source refs, no cycles |
| Semantic interpreter | Explicitly selected layout | SemanticAST | Ordered operands, layout provenance, separate operator/symbol/quantity references |
| Validation | Versioned target | ValidationReport | Six separate dimensions, no overall reliability score |

Source refs are local to an extraction snapshot, not universal IDs. Cross-adapter equivalence requires explicit matching evidence. Font name is not a unique font identity; raw PDF character code, glyph ID and Unicode are distinct. Font program/CMap digests are evidence identifiers, not decoded mappings. The adapter must document unsupported metadata and observed vs inferred information. Geometry is unrotated visible page points with top-left origin; original boxes and explicit affine transform retained. Page layout refs include paint/image evidence; font refs remain supporting metadata. Invisible/ambiguous paint must not be silently converted to a visible mathematical operator.

A spatial edge is not a mathematical relation. Candidate regions are source subsets, not final equations. Parse alternatives may share evidence across alternatives, but a single layout tree must account for every source item exactly once as a leaf or residual. A residual can be whitespace, prose, unsupported material or unresolved evidence; it is not automatically an error or a mathematical operand. Slot order and item order are meaningful; no sorting by source ID to manufacture mathematical order. No layout-to-semantic equivalence inferred from shape: subscripts can be species labels, indices or annotations. A selected alternative is explicit selection only, not proof of validation. No AST creation in this revision.

## Implementation boundaries and open items
The first version defines immutable typed records and executable identity/ownership checks; it does not yet decode CMaps, inspect actual PDF paint paths, infer spatial relations, rank alternatives, validate operator arity or perform semantic parsing. The protocol methods are interfaces, not deployed implementations. Validation methods check contracts, not actual PDF fidelity or physical correctness. Ordered layout nodes must explicitly represent leaves used by semantic nodes. Operator registry, source mapping for raw PDF stream operations, format migration and richer capability granularity remain future work. All modules must continue to permit UNKNOWN/NOT_EVALUATED instead of guessing.

## Migration gates

1. R1D40: PageIR adapter, source identity and capability inventory on 13 existing papers/316 pages using 5/5/3 matrix. Preserve legacy snapshots. No holdout.
2. R1D41: raw glyph/font/encoding evidence and cross-adapter comparison; handle ambiguous mapping without silent correction.
3. R1D42: page-level local graph and candidate proposals; compare with frozen legacy recall-first path. No annotation access during generation.
4. R1D43: recursive layout parser including fractions, scripts, delimiters, operator scopes; preserve unknowns.
5. R1D44: parse alternatives and global structural constraints; bounded complexity and explicit ambiguity.
6. R1D45: semantic AST conversion only from explicit interpretations; separate operator registry and semantic/scientific validation.
7. R1D46: fixed-profile full corpus integration and evaluation on existing data; 214 unannotated pages are not negatives.
8. R1D47: independent layout reference review and newly acquired generalization corpus only for testing; final holdout stays protected until freeze.

Do not change product defaults until extraction fidelity, localization, structural validation, AST validation, semantic validation and scientific assessment are explicitly evaluated as applicable. Synthetic regression is not independent verification. Use prior 241 draft regions as development localization diagnostics, not structural gold. Report repeated candidate/window occurrences separately from unique equations. Preserve prior source and revision hashes.
