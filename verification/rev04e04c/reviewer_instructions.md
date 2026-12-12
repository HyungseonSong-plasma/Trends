# Independent source review instructions

1. Use the listed original PDF (verify SHA-256) and one-based PDF page. Do not open product localization or failure traces before reviewing source. Record reviewer identity, date and source version in a separate copy of reviewer_packet.json; do not edit frozen packet.
2. For each draft object review kind, label, boundary and grouping. Decision CONFIRM / REVISE / REMOVE / UNCERTAIN; for REVISE specify proposed kind, label, bbox and reason. Coordinates are integer thousandths of visible page, top-left origin; include equation label, exclude table/figure caption; shared-caption panels one object. Keep proposed fields null for unchanged decisions. Record reason for uncertainty or disagreement.
3. Review each of the three page/type scopes independently: COMPLETE / PARTIAL / NOT_EVALUATED. Include missing objects with proposed new stable ID, kind, label, bbox and reason. Empty scopes require review too. Partial and cross-page cases are not silently counted complete.
4. Return the correction proposal as a new version, not an edited original. Resolve disagreements with independent adjudicator. No reviewer identity is authenticated by this form; no automatic acceptance. Product predictions and failure trace are separate developer-only files. For exact box review render local PDF with Poppler: pdftoppm -f PAGE -l PAGE -scale-to 1600 -png FILE output; convert pixel x/y to normalized thousandths using actual rendered width/height. This packet contains no article text or original page images.
5. The 21 pages are exposed development/regression material, not fresh holdout. The remaining 149 pages are not annotated. Scientific transcription/units/AST/cell/axis fidelity requires separate criteria.

## Page index

| Paper | PDF page | Equation | Table | Figure | Review |
|---|---:|---:|---:|---:|---|
| P001 | 4 | 2 | 0 | 1 | PENDING |
| P001 | 8 | 3 | 0 | 0 | PENDING |
| P001 | 12 | 3 | 0 | 2 | PENDING |
| P002 | 6 | 0 | 1 | 0 | PENDING |
| P002 | 11 | 0 | 0 | 2 | PENDING |
| P002 | 17 | 0 | 0 | 2 | PENDING |
| P003 | 8 | 2 | 0 | 0 | PENDING |
| P003 | 16 | 0 | 0 | 0 | PENDING |
| P003 | 24 | 0 | 0 | 1 | PENDING |
| P004 | 8 | 4 | 0 | 0 | PENDING |
| P004 | 16 | 0 | 0 | 1 | PENDING |
| P004 | 24 | 0 | 0 | 0 | PENDING |
| P005 | 5 | 0 | 0 | 1 | PENDING |
| P005 | 9 | 1 | 0 | 1 | PENDING |
| P005 | 13 | 0 | 0 | 0 | PENDING |
| P006 | 12 | 0 | 0 | 1 | PENDING |
| P006 | 23 | 0 | 0 | 1 | PENDING |
| P006 | 34 | 1 | 0 | 0 | PENDING |
| P007 | 2 | 12 | 0 | 0 | PENDING |
| P007 | 4 | 0 | 1 | 4 | PENDING |
| P007 | 6 | 5 | 1 | 2 | PENDING |
