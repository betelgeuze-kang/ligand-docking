# R7-SF-1 Native Scorer Worker (Wave 7 — production worker seam)

- **Status: deterministic/synthetic verification complete; real scoring remains
  PENDING APPROVAL / HOLD.**
- New worker module: `betelgeuze_engine_v2/docking/external_real_scorer_worker.py`.
- Integrated through the unchanged Wave 6 seams in
  `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py` and
  `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`.
- Real scorer calls in this wave: **0**. No native extension import/load, no
  `NativeScorerV1` call, no CASF input load, no molecule operation,
  minimization, or docking, and no production default was enabled. All Wave 7
  tests use synthetic identity bytes, synthetic shared contexts, and fake
  supervisors; the real supervisor is not invoked by these tests.
- Cumulative evaluator count remains **104**.

## 1. Production worker contract

The only approved production worker target is:

| Field | Approved value |
| --- | --- |
| `worker_module` | `betelgeuze_engine_v2.docking.external_real_scorer_worker` |
| `worker_attr` | `score_pose` |

`score_pose(payload)` is the supervisor entry point. It resolves
`ChemistryPoseScorerV1` through the reviewed `external_scorer_connector`
import path (`REAL_SCORER_MODULE` / `REAL_SCORER_QUALNAME`), never through
environment-controlled or caller-supplied module names. The worker module's
top-level imports are standard-library only; the scorer module (and therefore
Torch/native extension imports) is resolved lazily inside the worker process
only for a production call. All three pinned files are re-hashed before the
scorer is called:

- `scorer_v1.py` source SHA-256 `2aec60852e4d2ef3f4f0a852181efdec648f8a4abeb8adcdb82d35f61799bd81`;
- native extension SHA-256 `c914ca62e3cbf9abc052462a386ad702025b2176c0dd3d726456ba1ca27eff3c`;
- `Cargo.lock` SHA-256 `2b8cfac4162a1571c177ece26fe8e2b3ebea25306d87ce31f3243fe4e6e925d5`.

Before calling the scorer, the worker rebuilds the shared target context and
candidate proposal, reconstructs receptor/ligand `AllAtomSystem`s and the
authenticated docking authority, verifies the authority input receipt and the
scorer/config/backend identity, checks problem/search-space/pocket/topology
bindings, and constructs `ChemistryPoseScorerV1` with the pinned implementation
source, config, backend, options, and receipt. Only then does it call
`score_terms(proposal)`. Mismatches fail closed with worker error codes
(`WORKER_IDENTITY_MISMATCH`, `WORKER_CONTEXT_MISMATCH`,
`WORKER_AUTHORITY_MISMATCH`, `WORKER_BACKEND_MISMATCH`,
`WORKER_SCORER_FAILED`, etc.), never by falling back to a mock or a real call
with unverified inputs.

Worker request/response contracts (new in Wave 7, previous contracts intact):

- request: `r7-wave7-native-scorer-worker-request/1.0.0`
- response: `r7-wave7-native-scorer-worker-response/1.0.0`

The response is strict JSON and carries the total score plus every returned
term/count and binary64 hex encoding, backend receipt projection, scorer
id/version, proposal/context/config/authority/scorer-context fingerprints, and
a canonical `result_digest_sha256`. The adapter rejects a missing, malformed,
unbound, or tampered response before any `ScoreResult` is produced.

## 2. Adapter validation and production mock refusal

Production sessions are validated by `_validate_session`: the worker target
must be on the approved allowlist (`verify_approved_worker_identity`,
`APPROVED_WORKER_SEAMS`); names containing `mock`, `fake`, `synthetic`, `stub`,
or `dummy`, and any unlisted module/attribute, raise
`RealScorerCallBlockedError` with `SCORER_WORKER_NOT_APPROVED` before the
supervisor starts. The session must be
marked `scorer_kind = "ChemistryPoseScorerV1"` and `native_called = true`; the
test-double marker in a production session is rejected. Identity files and
context authority are verified before launch.

Worker responses are checked by `_verify_worker_response`: module and
attribute must match the session, the digest must verify, scorer id/version,
proposal, context, config, backend receipt, authority, and scorer-context
fingerprints must match expectations, the receipt projection must match the
session receipt digest, the terms document must pass
`_verify_terms_document`, and the total score must equal the returned total.
Any failure raises `SCORER_RETURN_CONTRACT_VIOLATION` (or the specific adapter
contract code) and is accounted as a started-call failure after a worker
starts.

A plain Wave 5 mock factory combined with `supervisor`, `scorer_loader`, or
`native_evaluator_counter` is rejected before the ledger is touched with
`Sf1ContextError("MOCK_REAL_MIXING")`. Mixing a mock result into the real
scoring path is therefore refused. The only synthetic execution path is the
explicit test seam `build_test_double_scorer_factory(...)` (factory marker
`is_test_double_seam = True`, `worker_attr = "_test_double_worker"`), whose
results are marked `scorer_kind = "test_double"` and `native_called = False`
and never count as real scorer calls. Production loader/factory paths never
fall back to that seam.

## 3. Supervisor boundary, timeout/crash, and accounting

The adapter calls the injected supervisor through the existing Wave 6
signature (`supervisor(worker_module, worker_attr, payload, *, wall_seconds,
memory_bytes)`), clamps wall time to 60 s and the entry's remaining total
budget, and performs one attempt (no retry). Supervisor outcome statuses
(`ok`, `timeout`, `memory_exceeded`, `crashed`, `protocol_error`,
`limits_unavailable`) are interpreted without changing the supervisor module
(Agent C ownership):

- `started=False`/`limits_unavailable`: pre-call refusal, no budget consumed.
- `started=True` timeout, memory, crash, or protocol failure: the call stays
  `started`, is accounted as failed/budget consumed, and the row is preserved;
  the ledger entry is finalized `FAILED` and the partial result is published.
- Worker successes are validated by the adapter; malformed/tampered returns
  remain started failures and are never recorded as completed.

Wave 7 tests exercise these paths through the production adapter/entry with a
deterministic fake supervisor returning these outcomes (and through the
explicit test-double seam), asserting exact
`calls_reserved/started/completed/failed/not_run/budget_consumed/pre_call_blocked`,
`real_scorer_calls`, and `native_evaluator_calls_before/after` values. No real
scorer/native call is made.

## 4. Address-space cap vs observed RSS (terminology correction)

The 4 GiB numeric value appears in two independent mechanisms and they must not
be described as one metric:

- **Virtual address-space cap:** per-call child `RLIMIT_AS`, passed by the
  adapter as the supervisor's legacy `memory_bytes` argument. It caps virtual
  address space, not resident/peak RSS. The adapter's canonical name is
  `SF1_MAX_ADDRESS_SPACE_BYTES`; `SF1_MAX_RSS_BYTES` remains as a documented
  backward-compatible alias for Wave 6 callers.
- **Observed RSS limit:** the entry's `ProcessResourceMonitor` samples the
  parent process's peak RSS via `resource.getrusage(RUSAGE_SELF).ru_maxrss`
  (observed host-process measurement). The entry keeps legacy
  `SF1_MAX_RSS_BYTES` / `RSS_LIMIT` names for Wave 5/6 compatibility, adds
  `SF1_MAX_OBSERVED_RSS_BYTES`, and reports both independent limits in the
  result `resource` object as `max_observed_rss_bytes` and
  `max_address_space_bytes` (legacy `max_rss_bytes` remains the observed-RSS
  monitor limit). The observed-RSS monitor does not measure the child worker
  and does not enforce `RLIMIT_AS`; the supervisor/child boundary enforces the
  address-space cap.

## 5. Tests and evidence

New deterministic test module:
`tests/unit/test_r7_sf_wave7_worker.py` (no real scorer/native import or
load). It covers: valid synthetic strict worker response accepted through
adapter/entry; mock/fake/synthetic/stub/dummy/unlisted worker and session
rejections; source/extension/config/receipt/authority mismatches; missing or
tampered terms, backend receipt, proposal, context, config, and digest;
timeout/crash outcome preservation and accounting; worker identity failures;
plain mock mixed into real hooks refused; and the explicit test-double seam
accepted and marked non-real. Existing `tests/unit/test_r7_sf_*.py` are rerun.

Evidence bundle: `r7-evidence/r7-sf-wave7/` (`pytest.log`, `ruff.log`,
`FILE-SHA.tsv`, `NOTES.md`, manifest validation output). Manifest validation is
run with `python3 tools/r7/validate_r7_evidence.py --manifest
r7-evidence/r7-sf-wave7/FILE-SHA.tsv` using relative paths from the worktree
root.

## 6. Remaining follow-ups (not changed by Agent B)

- `docs/r7/R7-SF-1-EXECUTION-BUDGET.md` (MAIN-owned) still describes the
  Wave 4 4 GiB line as "peak RSS"/"RSS"; MAIN should add an errata noting the
  address-space cap and observed-RSS monitor are distinct metrics.
- Agent C's supervisor uses the legacy `memory_bytes` argument name for
  `RLIMIT_AS`; if a future contract rename is desired, coordinate in Agent C's
  module/result fields. Current adapter uses the existing API unchanged.
- Real `ChemistryPoseScorerV1` execution remains blocked pending approval and
  real-pin verification; no production default is enabled.
