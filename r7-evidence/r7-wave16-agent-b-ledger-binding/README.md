# R7 Wave 16 Agent B — runner ledger binding store identity (P0-1)

Scope: runner-side part of review P0-1 only. `external_real_scorer_entry.py`
was read for caller requirements but **not edited**.

## Problem closed

- Binding-store location previously depended on ledger location and env override,
  and the approval artifact did not bind the binding-store identity.
- Binding stores now have durable metadata (`store.json`) carrying a contract,
  random `store_id`, store kind, and canonical store directory. The identity
  digest `store_sha256` covers all of these fields, so changing the store,
  moving it via the env override, or losing/corrupting its metadata fails
  closed.
- Synthetic and production stores are separated deterministically into
  `synthetic/` and `production/` subdirectories. Ledger roots under the resolved
  system temp directory are synthetic; all others are production. The env
  variable `BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY` now names the **base**
  directory; the kind subdirectory is always appended.
- Binding records now carry `approval_binding_store_sha256` and validate it.
- Real production integration must require `ledger_root_sha256` and
  `approval_binding_store_sha256` in the entry approval artifact and pass the
  latter to `claim_approval`. The runner enforces `ledger_root_sha256` when a
  store-bound approval is claimed with an execution approval digest
  (`APPROVAL_LEDGER_ROOT_REQUIRED`).

## Exact runner API (for MAIN entry integration)

Store APIs in `betelgeuze_engine_v2/docking/external_scoring_runner.py`:

```python
approval_binding_store_kind(ledger_root: object) -> str  # "synthetic" | "production"
approval_binding_store_base_directory(ledger_root: object) -> Path
approval_binding_store_directory(ledger_root: object) -> Path
approval_ledger_binding_directory(ledger_root: object) -> Path  # alias of store directory
initialize_approval_binding_store(
    ledger_root: object, *, now: datetime | None = None, create: bool = True
) -> dict[str, Any] | None
read_approval_binding_store_identity(ledger_root: object) -> dict[str, Any]
verify_approval_binding_store_identity(
    ledger_root: object, expected_approval_binding_store_sha256: object
) -> dict[str, Any]
check_approval_ledger_binding(
    approval_digest_sha256: str,
    ledger_root: object,
    *,
    expected_approval_binding_store_sha256: object | None = None,
) -> dict[str, Any] | None
ensure_approval_ledger_binding(
    approval_digest_sha256: str,
    ledger_root: object,
    *,
    run_id: str,
    now: datetime,
    expected_approval_binding_store_sha256: object | None = None,
) -> dict[str, Any]
```

Store identity dictionary fields:

- `contract` (`r7-sf1c-approval-binding-store/1.0.0`)
- `store_id` (random token; durable in `store.json`)
- `store_kind` (`"synthetic"` or `"production"`)
- `store_dir` (canonical absolute store directory)
- `created_at_utc`
- `store_sha256` (SHA-256 of the canonical identity fields above)

Approval / record fields:

- `ScoringRunApproval.approval_binding_store_sha256: str | None` and
  `ScoringRunApproval.create(..., approval_binding_store_sha256=None)`.
  The field is included in the approval digest only when non-None, preserving
  legacy approval digests.
- `ApprovalConsumption.approval_binding_store_sha256`
- `PersistentCallLedgerEntry.approval_binding_store_sha256`
- Binding record JSON key `approval_binding_store_sha256`
- `PersistentScoringCallLedger.claim_approval(..., approval_binding_store_sha256=None)`

Entry wiring expected from MAIN:

1. Production approval creation: call
   `initialize_approval_binding_store(ledger_root, now=...)`, store
   `identity["store_sha256"]` under approval field
   `approval_binding_store_sha256`, and include it in the approval digest.
2. Production approval verification: call
   `verify_approval_binding_store_identity(ledger_root, artifact.approval_binding_store_sha256)`
   read-only before side effects, then pass the expected identity to
   `check_approval_ledger_binding(digest, ledger_root, expected_approval_binding_store_sha256=...)`.
3. Run entry: pass `approval_binding_store_sha256=artifact.approval_binding_store_sha256`
   and `ledger_root_sha256=artifact.ledger_root_sha256` to `claim_approval`.
   `claim_approval` verifies the current store before writing the claim and
   persists the identity into the claim, call entries, and binding record.
4. Test-double / mock approvals may omit the field; legacy behavior is
   preserved.

## Error codes

- `APPROVAL_BINDING_STORE_MISSING` — store metadata absent during read/verify.
- `APPROVAL_BINDING_STORE_MISMATCH` — store metadata corrupt, wrong contract/kind,
  replaced `store_id`/directory, or approval/binding/claim store disagreement.
- `APPROVAL_LEDGER_ROOT_REQUIRED` — store-bound approval claimed with an
  execution approval digest but without `ledger_root_sha256`.
- C2 preserved: different ledger root raises `APPROVAL_LEDGER_MISMATCH` before
  any claim artifact; same-root replay raises `APPROVAL_REUSED`.

## Tests

`tests/unit/test_r7_wave16_ledger_binding.py` (new, 11 tests) covers store
metadata durability, synthetic/production separation, env-override relocation
failure, missing/corrupt/changed store fail-closed behavior, claim persistence,
`ledger_root_sha256` requirement, cross-root rejection, and same-root replay.
Existing targeted compatibility suites also pass. See `test-run.log`.

## Compatibility caveats / remaining risks

- Pre-Wave16 binding records without `approval_binding_store_sha256` fail closed
  as `FAILED_PERSISTENCE` (no migration). Fresh stores and isolated tests are
  unaffected.
- The env override now names the base directory rather than the exact binding
  directory; subdirectories are appended.
- The runner alone cannot distinguish real execution from test-double/mock
  execution. Mandatory `ledger_root_sha256` + binding-store identity for
  production approvals must be enforced in the entry (as coordinated with
  MAIN). Legacy direct claims without a store identity still auto-initialize a
  store on first binding; such legacy callers can be rebound if the env base is
  changed to a fresh store, so production entry must always supply and verify
  the approval-bound store identity.
- No migration of existing binding records or production registry directories
  was implemented.
