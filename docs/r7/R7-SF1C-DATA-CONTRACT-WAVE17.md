# R7 SF-1C Data Contract — Wave17

Date: 2026-12-16 (KST)
Agent: Wave17 Agent A (data contract)
Scope: Wave16 116-row matrix and 15 findings (9 blockers + 1 open gap + 5 Wave14-resolved).

## No execution
No scorer, evaluator, worker, native extension, CASF, docking, RDKit, or molecular computation was executed. No scorer/pocket authority, scientific validation, or real SF1C product run authority was created. Tests are synthetic; stored values are read-only evidence.

## Classification result
All 116 Wave16 rows were assigned deterministically to four categories:

| Category | Meaning | Rows |
|---|---|---:|
| A | Stored evidence only (SF1B worker dry-run receipt; not a product request) | 1 |
| B | Source converter / deterministic materialization from pinned stored inputs | 58 |
| C | Requires runtime observation (no execution in Wave17) | 33 |
| D | Requires scientific/user/caller authority decision | 24 |

The A/B/C/D counts are recorded in `audit-report.json` and every `provenance-matrix.tsv` row carries `wave17_category`, `wave17_status`, `wave17_treatment`, and evidence references. No B row invents a value; each is derived from the pinned SF1A/SF1B input named in the row.

## Finding status
Remaining before Wave17: **9 blockers + 1 gap** (10 open items). After Wave17: **8 blockers + 1 gap** (9 open items). All 5 Wave14-resolved findings remain resolved.

- **Closed at source-converter scope:** `LIGAND-REFERENCE-001` (all six reference rows 32–37; deterministic pure conversion validated in memory; only hashes/fingerprints/field facts persisted).
- **Kept open:** `CTX-SCHEMA-001`, `PROPOSAL-IDENTITY-001`, `LIGAND-TOPOLOGY-001`, `LIGAND-CHARGE-001`, `CANDIDATE-POSE-001`, `CANDIDATE-INGESTION-001`, `SCORER-IDENTITY-001`, `WORKER-REQUEST-001`, `PRODUCT-INTEGRATION-001`.
- **Preserved Wave14 resolution:** `CONTRACT-CONFLICT-001`, `PRODUCT-WORKER-BUG-001`, `DOC-CONTRACT-001`, `RECEPTOR-DIGEST-001`, `CANDIDATE-SCOPE-001`.

### LIGAND-REFERENCE-001 closure evidence
Inputs: `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/reference/record.json`, `receptor/record.json`, `receptor_reference.json`, `reference/coordinates.npy`, and pinned SF1A record/topology files.

Deterministic conversion (pure `AllAtomSystem`, no RDKit):
- reference coordinate digest: `76e9be5eee08fbe61c86aa7cfa4460c275222b5e306c821a3a49342b863e8de1` (matches stored `reference_coordinate_sha256`);
- reference system hash: `f8d3a13601d56687f54950e598e8dcb09434629309ada4dd363e336e36648cb5`;
- receptor system hash: `bf38142c6efd353a74229da2b3304c50d9c6e27187ae5269eaba00ff5a160007` (matches stored SF1B product receptor identity);
- reference ligand sha: `7711b1fcbdbfda6016ac5f831cdece0a65b727a1b5faf78b785c724bb72f50f6`;
- reference residue sha: `fcf8bf4225edae80e6520c12353c8c8504bf00d4597ff509f880d9d5e463fddc`;
- coordinate frame id: `r7-sf1c-frame-v1-74ea9e778b518b9c7c1782544c9802ad`;
- binding fingerprint: `cde546025e1b2c745963265f0d0a5a96e40011d09e7032d803db56112ac11e9f`.

Independent check: the same pure converter reproduces all four SF1B context ligand-system canonical hashes from the stored SF1A topology/coordinates (`970323ff...`, `a4fda007...`, `34150bfc...`, `b310c616...`). Closure is limited to the reference binding from pinned inputs and does **not** claim SF1C execution authorization or close `CTX-SCHEMA-001` / `PRODUCT-INTEGRATION-001`.

## Why other findings stay open
- **CTX-SCHEMA-001:** 7 of 16 rows materialized (context core); schema/contract, receptor structure and reference facts now exist, but 3 marker/internal fields require runtime materialization and 6 fields require caller/scorer/pocket authority.
- **PROPOSAL-IDENTITY-001:** 9 of 15 rows materialized (pose/hash/canonical surfaces); the remaining 6 need scorer/context runtime fingerprints.
- **LIGAND-TOPOLOGY-001:** 5 of 6 rows materialized (element/bond/formal-charge/structure-sha); the Gasteiger-dependent system hash still requires runtime observation.
- **LIGAND-CHARGE-001:** only schema/atom-count/limitation constants materialized (3/9); partial charges, RDKit version observations and charge model params require execution, and scientific validity is not asserted.
- **CANDIDATE-POSE-001:** 9 of 12 rows materialized (identity/mapping pose surfaces); source_kind/receipt runtime metadata and context-dependent identity remain open.
- **CANDIDATE-INGESTION-001:** 15 of 28 rows materialized; partial charges, runtime model versions, worker/scorer bindings, proposal/context fingerprints require authorized runtime or authority.
- **SCORER-IDENTITY-001:** only contract constant materialized; pin/config/backend/authority remain caller-owned.
- **WORKER-REQUEST-001:** contract, model indices and margin materialized; target systems, pocket definition, worker bindings and full payload require runtime/authority.
- **PRODUCT-INTEGRATION-001:** no real authorized bridge run; all rows remain C/D.
- **LIGAND-CHARGED/TOPOLOGY residual:** partial charge method remains a scientific/user decision; no claim of `scientifically_validated=True`.

## Evidence integrity
- Wave17 baseline `r7-evidence/r7-wave17-baseline/FILE-SHA.tsv`: 495 entries, sha256 `2f7dfb6f5c0b56cc036c5cfd2c6d96bb73f82c81c2f5a79950e33900f87f56ad`.
- Wave14 and Wave16 evidence manifests verify unchanged. Wave15 evidence files verify unchanged; `tests/unit/test_r7_wave15_data_contract.py` is changed by another lane (declared ownership drift; not edited by Agent A).
- Source baseline drift is recomputed dynamically at report generation from actual current bytes. Current count: 4 paths — `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`, `betelgeuze_engine_v2/docking/external_scoring_runner.py`, `tests/unit/test_r7_wave15_data_contract.py`, `tests/unit/test_r7_wave15_execution_controls.py`. The four legacy Wave5–7 test files are byte-identical to baseline again. Agent A modified no shared product source or shared Wave17 files owned by MAIN/B. `tests/unit/conftest.py` is reported as a new shared test file outside the baseline.

## Files
```
tools/r7/audit_sf1b_sf1c_data_contract_wave17.py
docs/r7/R7-SF1C-DATA-CONTRACT-WAVE17.md
tests/unit/test_r7_wave17_data_contract.py
r7-evidence/r7-wave17-agent-a-data-contract/{README.md,audit-report.json,provenance-matrix.tsv,finding-status.tsv,request-blocker-status.tsv,no-execution-statement.md,test-log.txt,FILE-SHA.tsv}
```

## Residual risks
- `ExternalReferenceBinding` closure is source-converter scope, not product-run scope.
- `CTX-SCHEMA-001`, `PRODUCT-INTEGRATION-001`, scorer/pocket authority, and scientific validation remain open.
- The A/B/C/D classification is a Wave17 audit decision, not product execution evidence.

## Persistence compatibility
No full product or authority object shape is persisted in any Wave17 evidence JSON. The converter materializes objects in memory to compute validation facts, then persists only the allowed non-object facts (component hashes/fingerprints, schema-id strings, counts, booleans, field-name lists, and validation results). This keeps the frozen Wave16 no-stored-product-object scan at 17/17 passing without editing Wave14/15/16 evidence or tools.
