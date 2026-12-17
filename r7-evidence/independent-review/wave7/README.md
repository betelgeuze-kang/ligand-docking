# R7 Independent QA — Wave 7 evidence

Worktree: `.worktrees/r6` (branch `agent/r6-product-hardening`).
Scope: independent verification of Agent A 1GPK explicit-H input preparation/runner,
Agent B native scorer worker/adapter/entry wiring, and the RLIMIT_AS-vs-RSS supervisor
accounting. Synthetic fixtures only: **no real CASF load, no NativeScorerV1/native scorer
call, no minimization/docking, no production activation**. Cumulative evaluator stays
**104**. Agent C did not edit Agent A/B product files; C edited its own
`betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` terminology/accounting only.
No Wave 6 tests or Wave 6 evidence files were modified.

Date: 2026-12-15 (Asia/Seoul).

## Product freeze (at final verification)

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `betelgeuze_engine_v2/docking/r7_1gpk_preparation.py` | 128618 | `1f8c4e28300f461e96f0d6395b2ffcd35af2a361aa8f59653c8d8c0e9f1cf2be` |
| `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py` | 63409 | `eb805dc3734b775317b2cf5ce3d3468a0655e4de34c1ab7f75d5cedcd801c2b6` |
| `betelgeuze_engine_v2/docking/external_real_scorer_worker.py` | 54728 | `a64a9f38fca9bc0a2f9d2ff2b2c2035f1662d7208aca65952849b9ce61cd1ce1` |
| `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py` | 42328 | `4dd39dbdde0c5d5093df426bb7ca443bfbe9b333c012bb4989b060d539373340` |
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | 90484 | `a804edbef9e4d8505173183f8a2be2d6856b0851fa22b49ddbf9b46805a8bb03` |
| `betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` | 45341 | `6405dd4c41bbf225fb4a3cab0e2347e0ffe69633154466db7484124a8cb90234` |

## Final verification

| Check | Result | Evidence |
| --- | --- | --- |
| New Wave 7 independent tests | **125 passed** (supervisor 24, explicit-H 12, tamper 12, worker 44, candidates 33) | `pytest-wave7.log` |
| Wave 5 independent limits + mixing regression | **39 passed** | `pytest-wave5-regression.log` |
| Wave 6 independent suite regression | **1 failed, 125 passed** at final run — initial run was 9 failed/117 passed; Wave 6 adapter/integration tests were updated externally at 13:54; remaining `test_production_path_success_with_synthetic_identity` fails entry receipt binding (`SCORE_CONTRACT_VIOLATION` at `external_real_scorer_entry.py:2260`) — routed to MAIN, not fixed by C | `pytest-wave6-regression.log` |
| Ruff check + format check | passed | `ruff-wave7.log` |
| Static audit tool | **35/35 checks passed, verdict PASS, exit 0** | `audit-wave7.json` |
| Evidence manifest validation | PASS (`validate_r7_evidence.py --manifest r7-evidence/independent-review/wave7/FILE-SHA.tsv`) | see final validation output |

## Commands

```bash
python3 -m pytest -q tests/unit/test_r7_independent_wave7_*.py
python3 -m pytest -q tests/unit/test_r7_independent_wave5_limits.py tests/unit/test_r7_independent_wave5_mixing.py
python3 -m pytest -q tests/unit/test_r7_independent_wave6_*.py
ruff check betelgeuze_engine_v2/docking/scorer_resource_supervisor.py tests/unit/test_r7_independent_wave7_*.py tools/r7/audit_wave7_input_worker.py
ruff format --check betelgeuze_engine_v2/docking/scorer_resource_supervisor.py tests/unit/test_r7_independent_wave7_*.py tools/r7/audit_wave7_input_worker.py
python3 tools/r7/audit_wave7_input_worker.py --json-out r7-evidence/independent-review/wave7/audit-wave7.json
python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave7/FILE-SHA.tsv
```

## Findings and residual limits

1. **Wave 6 independent adapter/integration regression** — initial run at 13:52 was
   9 failed/117 passed because the tests used the production seam `synthetic.worker`,
   which Wave 7 intentionally rejects (`SCORER_WORKER_NOT_APPROVED`; production allowlist
   is `external_real_scorer_worker:score_pose` only). Agent B confirmed the contract
   change is intended and made no edits to Wave 6 tests/evidence. Wave 6 adapter and
   integration tests were then modified externally at 13:54 (not by Agent C). Final run:
   **1 failed, 125 passed**. The remaining failure,
   `test_production_path_success_with_synthetic_identity`, hits
   `SCORE_CONTRACT_VIOLATION: production scorer result backend_receipt_sha256 does not
   match the approved scoring request` at `external_real_scorer_entry.py:2260`; the test's
   fake result receipt no longer matches the approved request binding. MAIN owns fixing
   this stale fixture and re-freezing or noting drift against the Wave 6 evidence
   manifest, whose hashes predate the 13:54 test edits.
2. **Entry naming backward compatibility** — `SF1_MAX_ADDRESS_SPACE_BYTES` /
   `SF1_MAX_OBSERVED_RSS_BYTES` and `max_address_space_bytes` / `max_observed_rss_bytes`
   were added, while legacy `SF1_MAX_RSS_BYTES`, `max_rss_bytes`, `RSS_LIMIT` remain for
   existing tests. RLIMIT_AS wording was corrected; legacy keys are not treated as peak
   RSS evidence.
3. **Supervisor** — `SUPERVISOR_CONTRACT` stays `r7-wave6-scorer-resource-supervisor/1.0.0`;
   new accounting fields (`address_space_limit_bytes`, `effective_address_space_limit_bytes`,
   `memory_limit_kind`, `peak_rss_bytes`, `accounting_contract`) are additive and
   `memory_bytes` backward compatibility is preserved. `peak_rss_bytes` is unobserved
   (`None`) unless supplied; no "peak RSS 4 GiB" claim is made.
4. **Static limitation** — the child's actually loaded native extension identity cannot be
   dynamically proven without a native scorer call (prohibited here); tests cover the
   adapter pins, worker response/receipt validation, and synthetic/fake worker seams only.

## Bundle contents

- `README.md` — this file.
- `FILE-SHA.tsv` — manifest validated by `tools/r7/validate_r7_evidence.py`.
- `pytest-wave7.log` — 125 passed.
- `pytest-wave5-regression.log` — 39 passed.
- `pytest-wave6-regression.log` — 9 failed, 117 passed (finding above).
- `ruff-wave7.log` — ruff check + format check.
- `audit-wave7.json` — audit report (35/35 PASS, evaluator 104, product file hashes).
