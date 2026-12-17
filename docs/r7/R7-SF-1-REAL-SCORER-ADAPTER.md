# R7-SF-1 Real-Scorer Adapter (Wave 6 — P0-1 / P0-5)

- **Status: reviewable adapter contract; real scoring remains PENDING APPROVAL / HOLD.**
- Module: `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py`.
- Real scorer calls in this wave: **0**.  No native extension was imported,
  loaded, or executed; no CASF input was loaded; no molecule operation,
  minimization, or docking was run.  All tests use synthetic files, a fake
  supervisor, and/or the explicit test-double seam.

## 1. Purpose and separation from the mock path

The adapter is the production-compatible factory for
`ChemistryPoseScorerV1` (`betelgeuze_engine_v2/docking/scorer_v1.py`).  It is
separate from the Wave 5 plain mock factory:

| Seam | Marker | Allowed in production path |
| --- | --- | --- |
| `build_production_scorer_factory(supervisor, scorer_loader)` | `is_production_seam = True` | Yes — requires both callable hooks |
| `build_test_double_scorer_factory(request, scorer, supervisor, authority, expected_context)` | `is_test_double_seam = True` | No — tests only; it calls an in-process fake scorer |
| plain Wave 5 `scorer_factory=lambda request: scorer` | none | No real hooks allowed; mixing with `supervisor` / `scorer_loader` / `native_evaluator_counter` raises `Sf1ContextError("MOCK_REAL_MIXING")` |

The production factory **never silently falls back to a mock**.  If either hook
is missing, the returned factory raises `RealScorerCallBlockedError`
(`REAL_SCORER_GATE_MISSING`) when called.  The entry reserves the call, records
`calls_pre_call_blocked` and a `FAILED_PRE_CALL` ledger entry, publishes the
partial result, and re-raises; the call is not retried.

## 2. Pin identity verified at runtime

The adapter re-hashes files with `hashlib.sha256` on every call, before any
worker is launched.  The reviewed pins are:

| Artifact | SHA-256 |
| --- | --- |
| Native extension | `c914ca62e3cbf9abc052462a386ad702025b2176c0dd3d726456ba1ca27eff3c` |
| `Cargo.lock` | `2b8cfac4162a1571c177ece26fe8e2b3ebea25306d87ce31f3243fe4e6e925d5` |
| `scorer_v1.py` source | `2aec60852e4d2ef3f4f0a852181efdec648f8a4abeb8adcdb82d35f61799bd81` |

`verify_native_extension_identity(extension_path, cargo_lock_path,
scorer_source_path, expected_*_sha256=...)` returns the observed digests and
raises `RealScorerCallBlockedError` with
`SCORER_IDENTITY_UNAVAILABLE` (missing/unreadable file) or
`SCORER_IDENTITY_MISMATCH` (digest mismatch).  The path is the path
of the already-loaded extension supplied by the trusted loader; the adapter
does not import or dlopen it.

The `ScorerV1Terms` result is bound back to the exact call identity by
`verify_score_terms_binding(...)`.  Mismatches on
`proposal_fingerprint_sha256`, `context_fingerprint_sha256`,
`config_fingerprint_sha256`, `backend_receipt_sha256`, or the optional
`authority_input_receipt_sha256` raise `SCORER_RETURN_CONTRACT_VIOLATION`; a
missing/non-finite `total_score` is the same error.  A worker return that fails
this binding after the supervisor started is counted as a started-call failure,
not as a pre-call refusal.

The common SF-1 context and the scorer's own authority must agree:
`verify_scorer_context_authority(...)` checks that the session's
`scorer_context_fingerprint_sha256` equals the prepared pin, that the loaded
authority digest is bound, and that the shared context's scorer id/version and
`scorer_config_sha256` match the pin.  Any disagreement raises
`SCORER_CONTEXT_AUTHORITY_MISMATCH` before a worker starts.

## 3. Loader / session contract

`build_production_scorer_factory(supervisor, scorer_loader)` returns a factory
`request -> scorer`.  `scorer_loader(request)` must return an object shaped like
`RealScorerSession` (or the class itself):

```python
worker_module: str                       # importable worker module
worker_attr: str                         # worker callable attribute
native_extension_path: str               # loaded extension path (hashed)
cargo_lock_path: str
scorer_source_path: str
authority_input_receipt_sha256: str
scorer_context_fingerprint_sha256: str
config_fingerprint_sha256: str
backend_receipt: Mapping[str, Any]
backend_receipt_sha256: str
scorer_kind: str = "ChemistryPoseScorerV1"
native_called: bool = True
payload_for_call: Callable[[pose, context], Mapping[str, Any]] | None = None
```

The loader is the only trusted source of the already-loaded scorer/session.
Loader exceptions are converted to `RealScorerCallBlockedError`
(`SCORER_LOADER_BLOCKED`), except typed adapter refusals.

## 4. Supervisor protocol (P0-4 boundary owned by Agent C)

The adapter **requires** an injected supervisor callable for the real path and
fails closed without one (`REAL_SCORER_GATE_MISSING`).  It does not enforce OS
limits itself.  The protocol expected from Agent C's
`scorer_resource_supervisor.run_supervised_call` is:

```python
outcome = supervisor(
    worker_module=<str>, worker_attr=<str>, payload=<JSON mapping>,
    wall_seconds=<float <= 60>, memory_bytes=<int 4 GiB>,
)
# outcome exposes: status, started, payload, error
```

- `status == "ok"` is required; other statuses are `timeout`, `memory_exceeded`,
  `crashed`, `protocol_error`, `limits_unavailable`.  They become
  `RealScorerSupervisorError` with code `SUPERVISOR_<STATUS>`.
- `started is False` (or `status == "limits_unavailable"`) means no worker was
  launched; the entry reclassifies the reserved call as pre-call blocked
  (`calls_started` is decremented to 0).  `started` true/unknown means the
  budget was consumed.
- `wall_seconds` is clamped to both the adapter's 60 s per-call cap and the
  entry's remaining total wall budget (`scorer._remaining_wall_seconds`).
- Only the worker named by the loader runs; the adapter sends only strict-JSON
  identity/payload fields.  There is no retry: exactly one supervisor call per
  reserved entry, even on failure.

The tests use a fake supervisor only (see
`tests/unit/test_r7_sf_wave6_adapter.py`,
`tests/unit/test_r7_sf_wave6_provenance.py`).  The real OS supervisor remains in
`betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` and is owned by
Agent C; MAIN wires it into this factory hook.

## 5. ScoreResult provenance (P0-5)

`ScoreResult` preserves `score: float` for backward compatibility and adds:

- `scoring_terms`: the complete `ScorerV1Terms` mapping (total score plus every
  individual term and its fingerprint bindings);
- `proposal_fingerprint_sha256`, `context_fingerprint_sha256`,
  `config_fingerprint_sha256`, `config_fingerprint_source`
  (`"ScorerV1Terms.config_fingerprint_sha256"`), `backend_receipt`,
  `backend_receipt_sha256`, `scorer_kind`, `native_called`,
  `return_value_digest` (canonical SHA-256 of the worker JSON payload),
  `scorer_context_fingerprint_sha256`, `authority_input_receipt_sha256`;
- `native_effective_config_status="NOT_VERIFIED"` and
  `native_effective_config_readback="NOT_VERIFIED"`.  The adapter does **not**
  claim native effective-config readback; attempting to set any other value is
  rejected by `ScoreResult`.

Every scored row carries the same fields; failed rows carry the error and
provenance fields that are known (no score, no fabricated terms).  The result
payload and ledger snapshots add the full `call_accounting` object (see
`docs/r7/R7-SF-1-CALL-ACCOUNTING.md`).

## Addendum — Wave 7 native worker and terminology (2026-12-15)

- The production worker seam is now concrete: `verify_approved_worker_identity`
  accepts only
  `(worker_module="betelgeuze_engine_v2.docking.external_real_scorer_worker",
  worker_attr="score_pose")`; mock/fake/synthetic/stub/dummy names and all
  unlisted targets raise `RealScorerCallBlockedError` with
  `SCORER_WORKER_NOT_APPROVED`. `_validate_session` applies the allowlist and
  requires `scorer_kind="ChemistryPoseScorerV1"` and `native_called=true`.
- `_verify_worker_response` validates the strict Wave 7 worker response:
  canonical digest, worker module/attribute, scorer identity, proposal,
  context, config, backend-receipt projection, authority and scorer-context
  fingerprints, terms document (via the worker's `_verify_terms_document`), and
  total-score equality. A missing receipt projection or any mismatch raises
  `SCORER_RETURN_CONTRACT_VIOLATION`; tampered terms/backend receipt/proposal/
  context are rejected. See `docs/r7/R7-SF-1-NATIVE-WORKER.md`.
- A plain mock factory combined with real hooks remains refused before the
  ledger (`Sf1ContextError("MOCK_REAL_MIXING")`). The explicit
  `build_test_double_scorer_factory(request, scorer, supervisor, authority, expected_context)`
  seam is test-only and marks results `scorer_kind="test_double"`,
  `native_called=false`; it never counts as a real scorer call.
- Terminology: the 4 GiB passed to the supervisor as legacy `memory_bytes` is a
  child `RLIMIT_AS` virtual address-space cap (`SF1_MAX_ADDRESS_SPACE_BYTES`),
  not peak/observed RSS. The legacy adapter alias `SF1_MAX_RSS_BYTES` is
  retained for Wave 6 callers and documented as an alias. The entry monitor's
  observed parent peak RSS is a separate limit
  (`SF1_MAX_OBSERVED_RSS_BYTES`). The `verify_native_extension_identity`
  mismatch code in the Wave 6 text above is corrected to
  `SCORER_IDENTITY_MISMATCH`.
