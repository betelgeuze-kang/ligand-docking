# R7 Wave 17 Agent B — production binding-store enforcement

Scope: Wave 17 P0 execution controls — enforce the production binding-store
kind and exact store identity across approval creation, approval loading,
verification, and claim. This task changed only the runner, the entry, the new
Wave 17 test file, and this new evidence directory. No existing Wave 14/15/16
evidence, fixtures, or tests were modified.

## Changes

### `betelgeuze_engine_v2/docking/external_scoring_runner.py`

- The approval artifact now explicitly binds `approval_binding_store_kind`
  alongside `approval_binding_store_sha256` and `ledger_root_sha256`:
  - `ScoringRunApproval.approval_binding_store_kind: str | None`
  - `ScoringRunApproval.create(..., approval_binding_store_kind=None)`
  - the kind is included in the approval digest payload when non-None
    (legacy approvals without the field keep their prior digest shape).
- `ApprovalConsumption` and `PersistentCallLedgerEntry` persist
  `approval_binding_store_kind`; durable binding records store and re-check
  both `approval_binding_store_sha256` and `approval_binding_store_kind`.
- Claiming accepts the approved store identity explicitly:
  `PersistentScoringCallLedger.claim_approval(..., approval_binding_store_sha256=None, approval_binding_store_kind=None, require_production_binding_store=False)`.
  A kind requires a store digest; explicit values must equal the approval
  artifact; effective values are verified against the durable store metadata
  and binding record before writing a claim.
- `require_production_binding_store=True` is path-derived and fail-closed:
  a synthetic ledger root is rejected before claim/lock/ledger write with
  `APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED`; missing store identity is
  `APPROVAL_BINDING_STORE_MISSING`; missing/mismatched kind is
  `APPROVAL_BINDING_STORE_KIND_MISMATCH`.
- Store identity helpers validate the declared kind and production requirement
  in addition to the existing contract/store_id/store_dir/`store_sha256`
  checks:
  - `initialize_approval_binding_store(ledger_root, *, now=None, create=True, expected_kind=None, require_production=False)`
  - `read_approval_binding_store_identity(ledger_root, *, expected_kind=None, require_production=False)`
  - `verify_approval_binding_store_identity(ledger_root, expected_approval_binding_store_sha256, *, expected_kind=None, require_production=False)`
  - `check_approval_ledger_binding(..., expected_approval_binding_store_kind=None, require_production_binding_store=False)`
  - `ensure_approval_ledger_binding(..., expected_approval_binding_store_kind=None, require_production_binding_store=False)`
  - `approval_binding_store_kind(ledger_root) -> "synthetic" | "production"`
  - `require_production_approval_binding_store(ledger_root) -> "production"`
- Synthetic and production stores remain deterministically separated under the
  base directory (`<base>/synthetic/store.json` and
  `<base>/production/store.json`). The environment override names the base
  directory; it never bypasses kind subdirectory resolution or store metadata
  identity. Changing the override after approval produces a different store
  identity and fails verification/claim closed.
- Fixed the `claim_approval` keyword-parameter/function-name shadowing by using
  the private helper `_binding_store_kind_for_ledger_root(self._root)` inside
  the method while keeping the public keyword argument name
  `approval_binding_store_kind`.

### `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`

- `Sf1ExecutionApproval` now has `approval_binding_store_kind`, includes it in
  the artifact digest payload when set, validates it on load, and accepts it in
  `Sf1ExecutionApproval.create(..., approval_binding_store_kind=None, require_production_binding=False)`.
  When a ledger root is supplied, the kind is derived/checked from that ledger
  root; `require_production_binding=True` requires a production ledger root and
  rejects a synthetic approval with
  `APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED` before creating an artifact.
- `verify_execution_approval(..., require_production_binding=False, require_production_binding_store_kind=None)`
  now verifies scorer identity first (preserving existing
  `SCORER_IDENTITY_MISMATCH` / `SCORER_IDENTITY_UNAVAILABLE` /
  `SCORER_IDENTITY_UNKNOWN` refusal behavior), then performs ledger-root,
  store-identity, store-kind, and durable approval-binding checks before any
  side effect. Real execution requires `ledger_root_sha256` and
  `approval_binding_store_sha256`; strict mode also requires
  `approval_binding_store_kind == "production"`.
- `run_approved_sf1_scoring` derives `strict_production_binding` from the
  production boundary (`scorer_factory is None`), passes
  `require_production_binding_store_kind` to verification, and passes
  `approval_binding_store_kind`, `approval_binding_store_sha256`, and
  `require_production_binding_store` to `claim_approval`; rejection happens
  after the identity gate and before claim/ledger writes.

## Exact new fields / codes for MAIN and QA

- Approval field: `approval_binding_store_kind: str | None`
- Record/claim fields: `approval_binding_store_kind: str | None`
- Entry verify parameter: `require_production_binding_store_kind: bool | None = None`
  (defaults to `require_production_binding` when None)
- Claim parameter: `require_production_binding_store: bool = False`
- New error codes: `APPROVAL_BINDING_STORE_KIND_MISMATCH`,
  `APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED`
- Existing Wave 16 codes retained: `APPROVAL_BINDING_STORE_MISSING`,
  `APPROVAL_BINDING_STORE_MISMATCH`, `APPROVAL_LEDGER_ROOT_REQUIRED`,
  `APPROVAL_LEDGER_MISMATCH`, `APPROVAL_REUSED`.

## Tests

- `tests/unit/test_r7_wave17_ledger_binding.py` (new, 7 tests): production
  approval creation rejects synthetic ledger roots, production-classified
  ledger passes approval creation, default `scorer_factory=None` rejects a
  synthetic approval before claim/factory, store metadata missing/changed and
  env-override changes fail closed, and direct runner claims enforce the
  production guard.
- `tests/unit/test_r7_wave17_independent_qa.py` (Agent C, 19 tests): passes.
- Targeted Wave 15/16 compatibility suites: pass together with the new tests —
  **83 passed** (see `test-run.log`).
- Pre-Wave-17 Wave 5-7 execution suites have **40 failures** under the
  intentional strict policy:
  - 39 failures: `test_r7_sf_wave5_entry.py` (1),
    `test_r7_independent_wave6_contract.py` (4),
    `test_r7_independent_wave6_integration.py` (10), and
    `test_r7_sf_wave7_worker.py` (24) call `run_approved_sf1_scoring` with the
    default production boundary and a synthetic `tmp_path` ledger, so they now
    fail closed with `APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED` before their
    old assertions. These tests were not modified by Agent B per ownership
    constraints; MAIN must update their setup to a production-classified ledger
    or supply a non-production test boundary.
  - 1 failure: `test_r7_wave15_data_contract.py::test_committed_report_binds_current_shared_source_and_test_pins`
    because the Wave 16 declared source pins no longer match the changed
    runner/entry hashes; this requires a Wave 17 declared-drift/report update by
    MAIN/Agent A, not an edit to Wave 15 evidence by Agent B.

## Compatibility caveats / remaining risks

- Strict production store-kind enforcement is intentionally breaking for
  approvals created by legacy tests on synthetic temporary ledgers with the
  real production boundary; this is the requested fail-closed behavior.
- Durable binding records from Wave 16 without a kind remain readable for
  legacy mock claims; when claimed through the strict production entry path
  they fail closed (`APPROVAL_BINDING_STORE_KIND_MISMATCH`) rather than being
  silently upgraded. Legacy direct claims may still auto-initialize a store on
  first binding (existing Wave 16 compatibility); production entry always
  binds and verifies an explicit production kind and identity.
- No migration was added for old binding records or old store metadata.
- No real scorer, native scorer, CASF loader, docking, or molecular computation
  was executed. All tests use in-memory/mock/synthetic doubles. See
  `NO-EXECUTION.md`.
