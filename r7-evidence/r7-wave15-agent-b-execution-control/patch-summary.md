# Wave 15 Agent B — patch summary

Synthetic-only changes. No existing test was modified, weakened, or xfailed.
Wave 14 evidence was untouched.

## `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`

### Constants/helpers
- Added `SF1_EXECUTION_COMMAND_CONTRACT` and `SF1_REQUEST_PACKAGE_CONTRACT`.
- Added `sf1c_execution_command`, `sf1c_command_sha256`,
  `sf1c_request_package_sha256`, `sf1c_execution_command_sha256`, and the
  canonical `_sf1c_execution_command_payload` builder.
- Extended approval mismatch codes with `APPROVAL_LEDGER_MISMATCH`,
  `APPROVAL_COMMAND_MISMATCH`, `APPROVAL_REQUEST_PACKAGE_MISMATCH`,
  `SCORER_IDENTITY_UNAVAILABLE`, and `SCORER_IDENTITY_UNKNOWN`.

### `Sf1ExecutionApproval`
- Added approval fields: `command`, `command_sha256`, `execution_command`,
  `execution_command_sha256`, `request_package_sha256`, and optional
  `ledger_root_sha256`.
- `__post_init__` derives missing command/request-package/execution-command
  values and validates any supplied values.
- `create` accepts the new optional bindings; existing callers that do not
  pass them keep working with derived values.
- `from_dict` requires the command/request-package fields, rejects unknown and
  missing fields, and validates command/request-package/execution-command
  digests.
- `_payload` includes all new binding fields, so the approval digest protects
  them.

### `verify_execution_approval`
- Verifies the request-package digest, exact command, command digest,
  canonical execution-command payload, and execution-command digest.
- Verifies an explicit `ledger_root_sha256` if present.
- Performs a read-only durable ledger-root binding check keyed by the
  execution approval digest via `check_approval_ledger_binding`, mapping a
  different root to `ApprovalMismatchError(APPROVAL_LEDGER_MISMATCH)`.
- Applies P0-7 identity policy when `require_verified_identity=True`:
  `MISMATCH -> SCORER_IDENTITY_MISMATCH`,
  `UNAVAILABLE -> SCORER_IDENTITY_UNAVAILABLE`, anything not `VERIFIED`
  (e.g. `UNKNOWN`) -> `SCORER_IDENTITY_UNKNOWN`.
- Synthetic/mock mode (`require_verified_identity=False`) still permits
  `UNAVAILABLE`, preserves the existing legacy mismatch behavior, and rejects
  unknown/undefined statuses with `SCORER_IDENTITY_UNKNOWN`.

### `run_approved_sf1_scoring`
- Determines production/test-double/real-entry mode before verification.
- Passes `require_verified_identity=production_mode` and the effective ledger
  root/command into `verify_execution_approval`, so P0-7 refusal happens
  before factory, monitor, ledger, or native-counter side effects.
- Adds optional `execution_command` parameter and rejects mismatched commands.
- Evaluator accounting mode is `MOCK_NOT_APPLICABLE` for synthetic/mock mode
  (honest `None` counts), `REAL_NATIVE_COUNTER` when a real-mode counter is
  supplied, or `REAL_COUNTER_UNAVAILABLE` when absent. Real counter readings
  are exact ints and the after value is persisted on the ledger.
- Passes request-package/command/ledger-root/evaluator fields into
  `claim_approval` and records the final evaluator count via
  `record_evaluator_after`.

## `betelgeuze_engine_v2/docking/external_scoring_runner.py`

- Added durable approval -> ledger-root binding support:
  `approval_ledger_root_sha256`, `approval_ledger_binding_directory`,
  `check_approval_ledger_binding`, `ensure_approval_ledger_binding`, and
  constants for the binding contract/directory/environment override.
- Final registry is global across ledger roots, not a sibling of one ledger
  root. `approval_ledger_binding_directory` uses
  `BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY` when set; ledger roots under the
  system temp dir use
  `/tmp/betelgeuze-sf1c-approval-ledger-bindings`; otherwise it uses
  `${XDG_STATE_HOME:-~/.local/state}/betelgeuze/sf1c-approval-ledger-bindings`.
- Binding records are JSON keyed by execution approval digest, created under a
  file lock with exclusive-create semantics and never removed.
- `claim_approval` accepts the optional execution approval digest plus
  request-package/command/evaluator-budget/ledger-root bindings. It checks the
  durable root binding before claiming and ensures the binding on entry.
- Claim and call records expose `request_package_sha256`, `command_sha256`,
  `evaluator_calls_before`, `evaluator_calls_after`, and
  `evaluator_counter_mode`.
- Added `record_evaluator_after` to persist the post-run evaluator count.
- Base direct claims without an execution approval digest keep their prior
  behavior for existing control compatibility.

## `tests/unit/test_r7_wave15_execution_controls.py` (new)

Nine synthetic tests covering P0-7 and execution-binding refusals:

1. Real-mode identity MISMATCH refused before factory/monitor/ledger/counter.
2. Real-mode identity UNAVAILABLE refused before side effects.
3. Real-mode identity UNKNOWN refused before side effects.
4. Real-mode identity `undefined` refused before side effects.
5. Real-mode VERIFIED reaches the execution path (ledger + monitor) and is
   stopped only by the fail-closed default production factory.
6. Synthetic/mock-mode UNAVAILABLE remains allowed and visible (4 calls).
7. Tampered command artifact refused with `APPROVAL_COMMAND_MISMATCH`.
8. Mismatched `execution_command` argument refused with
   `APPROVAL_COMMAND_MISMATCH`.
9. Tampered request package refused with
   `APPROVAL_REQUEST_PACKAGE_MISMATCH`.

## Handoff note

`external_real_scorer_entry.py` and `external_scoring_runner.py` were handed
to MAIN at 2026-12-16 01:31:58 +09:00. MAIN subsequently completed integration,
fixed C3/C5, and finalized the durable registry in the global form described
above. The final full regression is **2006 passed, 1 skipped** (log:
[`../r7-wave15-main-integration/pytest-full.log`](../r7-wave15-main-integration/pytest-full.log)).
This summary records Agent B's delivered behavior plus the final post-handoff
registry design; source hashes in `FILE-SHA.tsv` were refreshed after
integration.
