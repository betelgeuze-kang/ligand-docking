# Wave 18 Agent A — No-execution statement

Agent A did not run, and this audit tool does not contain a code path that
runs, any of the following:

- the real external scorer, `ScorerV1`, any backend implementation or any
  product scorer entry point;
- the external real scorer worker, a native extension, an evaluator, a
  preparation worker or a product bridge execution;
- CASF, docking, pose refinement, conformer generation or a trajectory;
- RDKit or any molecular/chemistry computation (the audit uses only the pinned
  SF-1A atom/element serialization and JSON/struct/SHA-256 helpers);
- any real SF1C scoring or execution request.

The only actions performed were reading frozen evidence and pinned SF-1A/SF-1B
files, performing in-memory source-to-source re-expressions (topology structure
and coordinate-identity hashes, schema/contract id strings, field-name lists,
counts and digest comparisons), and writing the new Wave 18 audit artifacts.

No authority value, responder identity, scorer identity, runtime identity,
pocket geometry, charge model, partial charge, scientific-validation or
product qualification was invented. `scientifically_validated` and
`product_value_materialized` remain false for every finding and row. The
working scorer/worker evaluator cumulative count is unchanged because no real
evaluator was called by Agent A; no real scoring, native, CASF, docking,
molecular computation or real evaluator call occurred in this work.

Evidence immutability: Wave 14, Wave 15, Wave 16 and Wave 17 manifests were
re-verified against their own expected SHA-256 values by the Wave 18 audit
report (`evidence_manifests.*.all_match`). No Wave 14-17 evidence, baseline
manifest, shared product module, B/MAIN-owned file or existing test was
modified.

Persistence rule: no full `ExternalScoringContext`, `ExternalLigandTopology`,
`ExternalReferenceBinding`, `ExternalPoseInput`, product `DockingProposal`,
`PreparedCandidateScoringInput`, `PreparedTargetScoringInputs`,
scorer/backend/native/pocket authority or product worker-request object shape
is stored in these Wave 18 JSON artifacts. Only schema/contract identifiers,
hashes/fingerprints, counts, field names and validation booleans are stored.
The audit report self-scan and the frozen Wave 16 scanner both report zero
product/authority object hits.
