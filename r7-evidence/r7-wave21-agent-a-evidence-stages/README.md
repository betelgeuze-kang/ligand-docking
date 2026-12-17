# R7 Wave 21 Agent A — SF-1C evidence-stage contract

- **ID:** `r7-wave21-agent-a-evidence-stages`
- **Owner/model:** Agent A, data-contract stage classification (static, read-only)
- **Status:** COMPLETE as a static evidence-stage contract with synthetic tests only; **production HOLD**.
- **Scope:** the 8 open SF-1C blockers / 14 required evidence entries recorded by Wave 19, plus the open gap `PRODUCT-INTEGRATION-001` (2 entries) for completeness.
- **Execution:** none. No SF-1C request approval, scorer/worker/native execution, docking, CASF, molecular calculation, real fixture/scorer execution, or product integration was performed. See [no-execution-statement.md](no-execution-statement.md).

## Result

All 14 remaining blocker evidence requirements were classified into exactly one lifecycle stage, and the gap was classified separately:

| Measure | Before | After |
| --- | ---: | ---: |
| Open findings | 9 (8 blockers + 1 gap) | 9 (8 blockers + 1 gap) |
| Open blocker evidence entries | 14 | 14 |
| G6 pre-approval blocker evidence entries | 14 | 12 |
| G6 pre-approval blocker findings | 8 | 7 |
| Deferred entries (outside pre-approval G6) | 0 | 4 (Worker 2 + Product 2) |
| Closed findings | 0 | 0 |

- **PRE_APPROVAL:** 7 blocker findings / 12 entries — CTX-SCHEMA-001 (R/A/S), PROPOSAL-IDENTITY-001 (R), LIGAND-TOPOLOGY-001 (R), LIGAND-CHARGE-001 (R/S), CANDIDATE-POSE-001 (R), CANDIDATE-INGESTION-001 (R/A), SCORER-IDENTITY-001 (R/A).
- **REQUEST_GENERATION:** 1 entry — WORKER-REQUEST-001 `RUNTIME_REQUIRED` (the request body is materialized with request generation, not as a precondition).
- **POST_REQUEST_APPROVAL:** 1 entry — WORKER-REQUEST-001 `AUTHORITY_REQUIRED` (approval to construct/store the worker-request body is the request-approval binding; requiring it beforehand is circular).
- **POST_EXECUTION:** 0 entries in the 8/14 blocker set; PRODUCT-INTEGRATION-001 `RUNTIME_REQUIRED` is POST_EXECUTION and its `AUTHORITY_REQUIRED` is POST_REQUEST_APPROVAL (gap, outside 8/14).
- **Finding stage rule:** a finding's stage is its latest class stage. Thus 7 findings classify PRE_APPROVAL, WORKER-REQUEST-001 POST_REQUEST_APPROVAL, PRODUCT-INTEGRATION-001 POST_EXECUTION; all remain OPEN.

No finding was closed, no `pre_approval_g6_required` flag was invented for deferred evidence, and no authority/scientific value was invented. `PRODUCT-INTEGRATION-001` is still a gap, not a blocker closure.

## Files

- Tool: `tools/r7/sf1c_wave21_evidence_stage_contract.py`
- Tests: `tests/unit/test_r7_wave21_evidence_stage_contract.py`
- Evidence directory: `r7-evidence/r7-wave21-agent-a-evidence-stages/`
  - `README.md` (this file)
  - `evidence-stage-contract.md`
  - `validation-report.json`
  - `evidence-stage-report.json`
  - `provenance-matrix.tsv` (16 requirement rows: stage, pre-G6 flag, finding-level required evidence/approval scope, closure gate, source hash, and missing/unverified statement)
  - `no-execution-statement.md`
  - `test-run.log`
  - `FILE-SHA.tsv` (hashes of all other files here)
- No Wave 14–20 file, external runner/scorer entry, fixture, shared product module, Wave 20 evidence, or Wave 21 baseline was edited.

Exact hashes of all delivered files are in [FILE-SHA.tsv](FILE-SHA.tsv).

## API for MAIN integration

The module exposes:

- `build_stage_classification(data_contract, closure_criteria) -> dict`
- `stage_classification_lookup(report=None) -> dict`
- `verify_external_evidence(evidence_root, manifest_path, *, data_contract, closure_criteria, expected_scope, expected_binding, now_utc=None, deferred_finding_ids=()) -> dict`
- `verify_pre_approval_external_evidence(...)` — alias of the verifier
- `build_synthetic_fixture(root, *, data_contract, closure_criteria, expected_binding, now_utc=None, deferred_finding_ids=()) -> dict`
- `build_validation_report() -> dict`
- `verify_baseline_entries(path=WAVE21_BASELINE_PATH) -> dict`

Canonical pre-approval contract: **7 findings / 12 evidence entries**; canonical deferrals: `WORKER-REQUEST-001`, `PRODUCT-INTEGRATION-001` (4 entries). Caller-supplied deferrals must be a subset of the canonical deferrals; unknown deferrals fail closed. Wave 20 manifest, record, and record-contract schemas are reused unchanged (`r7-sf1c-wave20-external-evidence/1.0.0`, `r7-sf1c-wave20-external-evidence-record/1.0.0`, `r7-sf1c-wave20-external-evidence-verification/1.0.0`).

**MAIN integration requirement:** the Wave 21 lifecycle must expect the 7/12 pre-approval partition and pass the worker and product findings as deferrals (or rely on the canonical deferrals). An invocation that still marks the old 8 findings / 14 entries as required fails closed with `EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH`. `AGENT_A` does not edit lifecycle or shared product modules.

Verification levels are reported separately: `HASH_VERIFIED`, `SEMANTIC_VERIFIED`, `AUTHORITY_VERIFIED`, `SCIENTIFICALLY_VALIDATED`. This static contract verifies only the first two for synthetic fixtures; the higher levels remain unverified and cannot be inferred from file hashes or schema conformance.

## Artifact presence and QA

- Real Wave 21 external-evidence manifest: absent. The verifier returns `met=false`, `status=MISSING_REAL_EXTERNAL_EVIDENCE`; no fake real manifest was written.
- Synthetic 7-finding / 12-entry pre-approval fixture: `met=true`, `status=EXTERNAL_EVIDENCE_VALID`, hash and semantic checks verified; deferred entries are `DEFERRED_NOT_PASSED`, never PASS.
- Synthetic status claims are test-only: fixture scope `SYNTHETIC_TEST_FIXTURE`, no authority verification, no scientific validation, no execution authorization.
- A synthetic legacy 8-finding / 14-entry fixture (with WORKER required) is rejected with structured errors and `EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH`.

## Verification

Commands and results are recorded in [test-run.log](test-run.log): Wave 21 tests passed, and targeted Wave 15–20 data-contract tests passed. The Wave 21 baseline has 511 entries and all 511 match the current working tree; the baseline file's SHA-256 is pinned in the tool and validation report. The Wave 19 closure-criteria source, Wave 18 data-contract report, and Wave 20 G6 tool are pinned by hash in `validation-report.json`.

## Remaining authority blockers (cannot close without real authority/execution)

The 8 blockers remain open because no real product-authority record, authentic scorer/native receipt, executed SF-1C bridge runtime, scientific charge decision, or product execution exists in this workspace. The gap remains open because no authorized `ProductBridgeResult` and child artifacts exist. This work supplies only the stage boundary contract and a fail-closed verifier; it does not create those authorities or substitute synthetic artifacts. See [evidence-stage-contract.md](evidence-stage-contract.md) for per-finding inputs, required evidence, stage/closure gates, and limitations.
