# R7 Independent QA — Wave 7

Status: **COMPLETE (QA evidence only; no production activation, no real CASF load, no scorer call, no minimization/docking)**.

Worktree: `.worktrees/r6` (branch `agent/r6-product-hardening`).
Evaluator count at authoring: **104** (unchanged; this QA work makes no evaluator call).
Scope of this report: independent verification of Agent A's 1GPK explicit-H preparation
contract, Agent B's native scorer worker / adapter / entry wiring, the RLIMIT_AS-vs-RSS
resource-supervisor accounting, and static source audit. Product implementation files
were **not** edited by Agent C except the Agent-C-owned
`betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` terminology/accounting fix.

## 1. Product freeze at verification time

Sizes and SHA-256 of the six Wave 7 product files audited (also recorded in the evidence
manifest):

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `betelgeuze_engine_v2/docking/r7_1gpk_preparation.py` | 128618 | `1f8c4e28300f461e96f0d6395b2ffcd35af2a361aa8f59653c8d8c0e9f1cf2be` |
| `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py` | 63409 | `eb805dc3734b775317b2cf5ce3d3468a0655e4de34c1ab7f75d5cedcd801c2b6` |
| `betelgeuze_engine_v2/docking/external_real_scorer_worker.py` | 54728 | `a64a9f38fca9bc0a2f9d2ff2b2c2035f1662d7208aca65952849b9ce61cd1ce1` |
| `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py` | 42328 | `4dd39dbdde0c5d5093df426bb7ca443bfbe9b333c012bb4989b060d539373340` |
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | 90484 | `a804edbef9e4d8505173183f8a2be2d6856b0851fa22b49ddbf9b46805a8bb03` |
| `betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` | 45341 | `6405dd4c41bbf225fb4a3cab0e2347e0ffe69633154466db7484124a8cb90234` |

Related product docs reviewed as source context:
`docs/r7/R7-1GPK-PREPARATION-CONTRACT.md`, `docs/r7/R7-1A-2-INPUT-COMPATIBILITY-REQUEST.md`,
`docs/r7/R7-SF-1-NATIVE-WORKER.md`, `docs/r7/R7-SF-1-CALL-ACCOUNTING.md`,
`docs/r7/R7-SF-1-REAL-SCORER-ADAPTER.md`, `docs/r7/R7-SF-1-EXECUTION-ENTRY.md`,
`docs/r7/R7-SF-1-EXECUTION-BUDGET-W7-ERRATA.md`.

## 2. Independent tests (`tests/unit/test_r7_independent_wave7_*.py`)

All fixtures are synthetic; no real CASF load, no `NativeScorerV1`/native scorer call,
no minimization or docking.

| File | Tests | Result | Main coverage |
| --- | ---: | ---: | --- |
| `test_r7_independent_wave7_explicit_h.py` | 12 | 12 passed | Explicit-H input compatibility: PRESERVE_EXPLICIT_H default accepts the 37-atom (18 heavy, 19 H, C15H19N2O, net charge +1) hydrogenated input with all coordinates and atom order preserved; no double H addition; REBUILD_H_FROM_HEAVY is explicit-only; heavy-only input refused under preserve; element/charge/coordinate/order tamper rejection; hydrogen heavy-parent mapping; 6YQW methyl-H geometry regression; `rev7_proposal_sha256` is optional and no value is backfilled; frozen CASF SHA / mapping SHA / REV7 results TSV SHA bindings reject tamper. |
| `test_r7_independent_wave7_tamper.py` | 12 | 12 passed | Frozen REV7 TSV SHA `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a` and input SHA anchors (1gpk_159/182/194/231, 1gpk_ligand); candidate replacement/order changes among the fixed four blocked; single-use claim behavior; failure accounting and denominators; scorer calls blocked in preparation runner; no backfilled proposal SHA. |
| `test_r7_independent_wave7_candidates.py` | 33 | 33 passed | Candidate set: fixed four IDs/order, mapping/CASF/atom-count tampering rejected, explicit proposal override validation, binding order/duplicate/missing/unapproved rejection, isolated 2-Mol loader tuple contract (Mol0 ligand, Mol1 pocket diagnostic-only), role checks, single-use claim consumption and failure accounting/denominators, runner `RUNNER_SCORER_STATUS == "BLOCKED"`, scorer imports/calls absent. |
| `test_r7_independent_wave7_worker.py` | 44 | 44 passed | Native scorer worker: mock/synthetic/fake worker mixing into the production path rejected (`SCORER_WORKER_NOT_APPROVED`); approved import path `external_real_scorer_worker:score_pose`; source SHA / native extension SHA / Cargo.lock SHA / config identity binding enforced on tamper; strict worker response terms/backend receipt/proposal/context/config/authority/scorer-context validation; receipt projection validation; supervisor timeout/memory/crash preserves call state/accounting; statically testable child loaded native extension identity behavior via synthetic workers/fakes (actual child native load never performed). |
| `test_r7_independent_wave7_supervisor.py` | 24 | 24 passed | RLIMIT_AS vs RSS distinction: `address_space_limit_bytes` (and legacy `memory_bytes`) describe the virtual address-space cap, never called peak RSS; `peak_rss_bytes` is observed RSS and defaults unobserved; `memory_limit_kind`; additive `accounting_contract` `r7-wave7-rlimit-as-accounting/1.0.0`; backward-compatible `SUPERVISOR_CONTRACT` unchanged; alias/validation behavior; timeout and memory-exceeded limits still behave and report proper status/exit/accounting. |
| **Total** | **125** | **125 passed** | `pytest-wave7.log` |

### Supervisor accounting change (Agent C-owned file)

`scorer_resource_supervisor.py` now states explicitly that its limit is an **RLIMIT_AS
virtual address-space cap**, not peak RSS, and separates the two concepts:

- Kept backward-compatible keys/behavior: `SUPERVISOR_CONTRACT` remains
  `r7-wave6-scorer-resource-supervisor/1.0.0`; `memory_bytes` keyword and result field,
  `effective_memory_limit_bytes`, `limits_enforced`, `status`, exit codes and
  timeout/memory classification are unchanged.
- Added `address_space_limit_bytes` keyword alias (mutually exclusive with a disagreeing
  `memory_bytes`; both accepted only if equal).
- Added result fields: `address_space_limit_bytes`, `effective_address_space_limit_bytes`,
  `memory_limit_kind` (`"RLIMIT_AS"` when enforced), `peak_rss_bytes` (observed RSS, `None`
  when not measured), and `accounting_contract` = `r7-wave7-rlimit-as-accounting/1.0.0`.
- `peak_rss_bytes` is explicitly not populated by the current child limits path; no claim
  of a measured RSS peak is made.
- The adapter/entry also gained additive naming (`SF1_MAX_ADDRESS_SPACE_BYTES`,
  `SF1_MAX_OBSERVED_RSS_BYTES`, `max_address_space_bytes`, `max_observed_rss_bytes`) while
  retaining legacy keys for existing tests; entry's RLIMIT_AS wording was corrected.

## 3. Static audit tool

`tools/r7/audit_wave7_input_worker.py` (read-only AST/source audit; no product import,
no CASF load, no worker spawn, no scorer call):
**35 checks, 35 passed, verdict PASS, exit 0**. Evidence: `audit-wave7.json`.

Check groups: input contract/policy/atom counts/REV7 TSV SHA/CASF anchors/mapping anchors/
candidate set/frame anchors/proposal optional/no backfill/scorer blocked/CASF loader
blocked/tuple roles/single-use claim/preflight-before-claim/failure accounting/approval
bindings; worker contracts/top-level imports/approved path/forbidden names; adapter pins/
response validation/receipt projection/supervisor call/session rejects mock; entry
post-result validation and RLIMIT_AS terminology; supervisor contracts/fields/RLIMIT_AS
semantics/back-compat kwarg/vocabulary; QA test presence.

Limitations recorded in the audit report: it is static source/AST only; behavioral
guarantees are in the pytest suite; evaluator count remains 104; child-process loaded
native extension identity cannot be proven from static text alone (adapter pins and
worker response checks are reviewed source facts, and tests use synthetic workers/fakes).

## 4. Regression checks and findings routed to MAIN

- New Wave 7 independent suite: **125 passed**.
- Prior Wave 5 limits + mixing: **39 passed** (`pytest-wave5-regression.log`).
- Prior Wave 6 independent suite: first run at 13:52 gave **9 failed, 117 passed**
  (`pytest-wave6-regression.log`). **Finding routed to MAIN and Agent B, not fixed by
  Agent C** (Agent C did not modify Wave 6 tests or Wave 6 evidence):
  - Wave 6 adapter failures: `test_production_identity_missing_files_blocked`,
    `test_production_identity_mismatch_blocked`,
    `test_production_success_provenance_and_worker_payload`,
    `test_production_terms_binding_tamper_blocked`,
    `test_production_missing_terms_blocked`, `test_production_supervisor_failure_is_typed`.
  - Wave 6 integration failures: `test_production_session_identity_failure_blocks_before_worker`,
    `test_production_path_success_with_synthetic_identity`,
    `test_production_limits_unavailable_should_be_pre_call_blocked`.
  - Cause: these Wave 6 tests use production worker seam `synthetic.worker`/test-double
    naming. Wave 7 intentionally changed the production allowlist to only
    `betelgeuze_engine_v2.docking.external_real_scorer_worker:score_pose` and rejects
    mock/fake/synthetic/stub/dummy names with `SCORER_WORKER_NOT_APPROVED` before
    identity/limits checks. Synthetic workers remain usable only through the explicit
    test-double seam (`build_test_double_scorer_factory` / `_test_double_worker`).
  - Disposition: Agent B confirmed the change is intended and that Agent B's own Wave 6
    tests pass (282) with no Wave 6 test/evidence edits by B. MAIN owns the decision to
    update the stale Wave 6 independent tests in place to the approved-seam contract with
    a `HISTORICAL_SOURCE_DRIFT` note (old Wave 6 evidence remains historical only).
- **External update observed during this QA run:** `tests/unit/test_r7_independent_wave6_adapter.py`
  and `tests/unit/test_r7_independent_wave6_integration.py` were modified outside Agent C
  at 13:54. Final re-run: **1 failed, 125 passed** (`pytest-wave6-regression.log`).
  Remaining failure: `test_production_path_success_with_synthetic_identity` —
  `Sf1ScorerError: SCORE_CONTRACT_VIOLATION: production scorer result
  backend_receipt_sha256 does not match the approved scoring request` raised at
  `external_real_scorer_entry.py:2260`. The test still monkeypatches
  `verify_native_extension_identity` to a synthetic identity and expects the session's
  fake result (backend receipt SHA_D) to pass the entry's new post-result receipt binding;
  the entry correctly rejects the mismatch. This appears to be the remaining stale Wave 6
  test fixture, not a product defect; routed to MAIN and left unedited by Agent C.
  The changed Wave 6 test files also post-date the Wave 6 evidence manifest, so that
  historical manifest needs a MAIN-owned re-freeze or drift note.
- Entry naming note (resolved by Agent B before final audit): legacy `SF1_MAX_RSS_BYTES`,
  `resource["max_rss_bytes"]`, and `RSS_LIMIT` remain for backward compatibility, but the
  audit verifies the RLIMIT_AS wording is corrected and additive address-space/observed-RSS
  names exist. Legacy names are not used as evidence of peak RSS in this report.
- Remaining limitation: the child process's actually loaded native extension identity is
  not dynamically proven here (no native scorer call is permitted); this is tested only as
  far as synthetic workers, fake workers, adapter pins, and response-contract validation
  allow.

## 5. Commands

```bash
python3 -m pytest -q tests/unit/test_r7_independent_wave7_*.py
python3 -m pytest -q tests/unit/test_r7_independent_wave5_limits.py tests/unit/test_r7_independent_wave5_mixing.py
python3 -m pytest -q tests/unit/test_r7_independent_wave6_*.py
ruff check betelgeuze_engine_v2/docking/scorer_resource_supervisor.py tests/unit/test_r7_independent_wave7_*.py tools/r7/audit_wave7_input_worker.py
ruff format --check betelgeuze_engine_v2/docking/scorer_resource_supervisor.py tests/unit/test_r7_independent_wave7_*.py tools/r7/audit_wave7_input_worker.py
python3 tools/r7/audit_wave7_input_worker.py --json-out r7-evidence/independent-review/wave7/audit-wave7.json
python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave7/FILE-SHA.tsv
```

Ruff: `check` passed; `format --check` passed (evidence `ruff-wave7.log`).

## 6. Evidence bundle

`r7-evidence/independent-review/wave7/` contains `README.md`, `FILE-SHA.tsv`,
`pytest-wave7.log`, `pytest-wave5-regression.log`, `pytest-wave6-regression.log`,
`ruff-wave7.log`, `audit-wave7.json`. Manifest validation status is recorded in
`README.md` after the final run.
