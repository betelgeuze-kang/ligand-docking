# Wave 15 Agent B — Execution Control evidence

Scope: Wave 15 SF-1C execution controls (C1 command binding, C2 durable
approval/ledger-root binding, C6 request-package/command/evaluator-budget
binding) and the P0-7 runtime-identity policy.

All validation in this package is synthetic. No native extension was loaded,
no real scorer was imported or called, no CASF input was read, and no docking,
scoring, or molecular computation was performed.

Wave 14 evidence was not modified. This package only creates
`r7-evidence/r7-wave15-agent-b-execution-control/`.

## Deliverables

- `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`
- `betelgeuze_engine_v2/docking/external_scoring_runner.py`
- `tests/unit/test_r7_wave15_execution_controls.py` (new; 9 P0-7 tests)

### Ownership handoff

The two owned source files were edited by Agent B and then handed exclusively
to MAIN at 2026-12-16 01:31:58 +09:00. MAIN subsequently edited both files for
C3/C4/C5 integration. `FILE-SHA.tsv` records hashes at evidence-generation time
(post-handoff integration state). The new test file was not modified after
Agent B created it.

### Post-handoff integration status

After Agent B's handoff, MAIN completed the integration, fixed C3/C5, and
finalized the durable ledger-binding registry in the global form documented
below. The final full regression is **2006 passed, 1 skipped** (log:
[`../r7-wave15-main-integration/pytest-full.log`](../r7-wave15-main-integration/pytest-full.log)).
The test results and pytest logs in this package are retained as historical
Agent B snapshots; they are not the final integration result.

## Design summary

### C1 — approval binds the exact execution command

`Sf1ExecutionApproval` now carries `command`, `command_sha256`,
`execution_command`, `execution_command_sha256`, and
`request_package_sha256`. Canonical command payloads and digests are derived in
`__post_init__` and `create`. `from_dict` requires the new fields, rejects
unknown/missing fields, and re-validates command/request-package digests.
`verify_execution_approval` rejects a tampered command payload, digest, or
explicit `execution_command` argument with `APPROVAL_COMMAND_MISMATCH` before
any scorer, ledger, monitor, or evaluator side effect.

### C2 — approval is durably bound to one ledger root

The approval artifact may carry an optional `ledger_root_sha256`, but the
Wave 5 fixture creates approvals without knowing a ledger root. The durable
binding is therefore established on the first claim: `claim_approval` records
`execution_approval_digest_sha256 -> canonical ledger_root_sha256` in a
persistent registry.

- The registry is global across ledger roots (not a sibling of one ledger
  root), so replay through an unrelated directory cannot evade the binding.
  `approval_ledger_binding_directory(ledger_root)` resolves it as:
  - `BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY` when that environment override
    is set;
  - `/tmp/betelgeuze-sf1c-approval-ledger-bindings` for ledger roots under the
    system temporary directory (using the resolved system temp dir, normally
    `/tmp`);
  - otherwise `${XDG_STATE_HOME:-~/.local/state}/betelgeuze/sf1c-approval-ledger-bindings`.
- Binding records are `<execution-approval-digest>.json` in that global
  registry, created under a file lock with exclusive-create semantics and never
  removed.
- `verify_execution_approval` performs a read-only binding check before any
  side effect; a different ledger root raises `ApprovalMismatchError` with
  code `APPROVAL_LEDGER_MISMATCH`.
- `ensure_approval_ledger_binding` uses a file lock and exclusive create, so
  two roots racing for one approval produce exactly one binding.
- On process restart or a fresh ledger instance the JSON binding remains on
  disk and is re-checked. The same approval under ledger-a succeeds once;
  replay or use under ledger-b fails closed. The binding is keyed by the
  execution approval digest when supplied, preserving direct base-run
  `claim_approval` compatibility used by existing controls.

### C6 — claim/call records bind request package, command, and evaluator budget

Claim records and call entries carry `request_package_sha256`,
`command_sha256`, `evaluator_calls_before`, `evaluator_calls_after`, and
`evaluator_counter_mode`; the approval payload carries the request-package and
command digests. In mock mode the evaluator fields are present with honest
`None` / `MOCK_NOT_APPLICABLE` semantics (no fabricated counts). In real mode
with a native counter, before/after values are exact non-negative integers and
the after value is recorded on the ledger via `record_evaluator_after`.

### P0-7 — runtime identity policy

Mode is determined before verification and
`verify_execution_approval(..., require_verified_identity=production_mode)` is
called before any factory, monitor, ledger, or native-counter side effect.

- Real execution mode: `VERIFIED` may proceed; `MISMATCH` raises
  `SCORER_IDENTITY_MISMATCH`; `UNAVAILABLE` raises
  `SCORER_IDENTITY_UNAVAILABLE`; any other/undefined status raises
  `SCORER_IDENTITY_UNKNOWN`.
- Synthetic/mock mode: `UNAVAILABLE` remains allowed and visible in the
  result (`scorer_identity_status="UNAVAILABLE"`), preserving
  `test_control1_identity_unavailable_is_visible_not_silently_verified`
  (4 mock calls, 4 scored, 0 real calls).

## Test results (Agent B historical snapshots)

The counts below describe Agent B's pre-integration run; the accompanying
pytest logs are kept as historical snapshots. Final integration status is
2006 passed, 1 skipped as noted above.

Regression command (9 files):

```text
python3 -m pytest -q \
  tests/unit/test_r7_sf1c_execution_controls.py \
  tests/unit/test_r7_sf_wave5_context.py \
  tests/unit/test_r7_sf_wave5_entry.py \
  tests/unit/test_r7_sf_wave5_ledger_f1.py \
  tests/unit/test_r7_sf1b_sf1c_product_connection.py \
  tests/unit/test_r7_sf1b_sf1c_data_contract.py \
  tests/unit/test_r7_sf1b_sf1c_compat_w12.py \
  tests/unit/test_r7_wave14_runtime_identity.py \
  tests/unit/test_r7_wave15_execution_controls.py
```

Result: **129 passed, 5 failed** in 8.07s (full log:
`pytest-agent-b.log`).

Required Wave 15 Agent B regression set (the six files excluding the three
extra contract/compat/identity files): **105 tests, 101 passed, 4 failed**.
The only failures in the required set are the expected Wave 14 intentional
defect assertions:

- `test_control3_pre_call_failure_publishes_documented_row`
- `test_control3_cancellation_accounted_as_cancelled`
- `test_control3_resource_limit_after_success_publishes_partial_evidence`
- `test_control5_publish_before_finalize_fails_closed`

C1, C2, C4, and C6 controls pass in this snapshot. In particular, all three
C4 controls pass; the assignment anticipated one C4 failure, but this run
observed 3/3 passing.

New P0-7 tests in `tests/unit/test_r7_wave15_execution_controls.py`:
**9 passed** (real-mode MISMATCH, UNAVAILABLE, and UNKNOWN/undefined refusals
with zero factory/monitor/ledger/counter side effects; real-mode VERIFIED
proceeds to the fail-closed default factory; synthetic-mode UNAVAILABLE remains
allowed and visible; tampered command artifact, mismatched command argument,
and tampered request package are refused before side effects).

### Historical extra observation (resolved after handoff)

In Agent B's pre-integration snapshot,
`tests/unit/test_r7_sf1b_sf1c_data_contract.py::test_committed_report_is_reproducible`
failed because the Wave 14 Agent A audit report pinned the baseline SHA-256 of
`external_real_scorer_entry.py` (`a804edbe...`). Legitimate Wave 15 source
edits changed that file, so recomputing the report no longer matched the
immutable Wave 14 evidence. Agent B did not edit Wave 14 evidence or that
test. The final MAIN integration regression reports 2006 passed / 1 skipped
(0 failures), so this issue was resolved during Wave 15 integration.

No existing test was modified, weakened, or xfailed. Wave 14 evidence remains
untouched.
