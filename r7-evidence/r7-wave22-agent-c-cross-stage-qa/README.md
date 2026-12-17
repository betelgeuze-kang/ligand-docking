# Wave 22 Agent C cross-stage independent QA evidence

Status: **COMPLETE — independent synthetic cross-stage QA passed; no source,
shared test, fixture, baseline, or Wave 14–21 evidence was modified by Agent C.**

Phase 1 (read-only baseline/evidence integrity) was recorded at
`2026-12-16T08:46:32Z`–`2026-12-16T08:50:30Z`. Phase 2 (independent synthetic
tests and final rerun) was recorded at `2026-12-16T09:07Z`–`09:12Z` after the
MAIN/A mapping signal and the Wave 22 contract freeze.

## Scope and ownership

Agent C created/edited only:

- `tests/unit/test_r7_wave22_cross_stage_qa.py` (new; 11 test cases)
- `r7-evidence/r7-wave22-agent-c-cross-stage-qa/**` (this directory)

The Phase 1 note about a file named `test_r7_wave22_independent_qa.py` was
superseded by the lead's later Phase 2 filename
`tests/unit/test_r7_wave22_cross_stage_qa.py`; only the latter exists.

No existing product source, shared test, fixture, baseline, Wave 14–21
evidence directory, or another agent's Wave 22 evidence directory was edited.
Only this directory's files and the new independent test file were written.

No real execution occurred:

- No scorer, evaluator, native extension, worker, CASF loader, docking/search,
  molecular calculation, product bridge, or real SF-1C approval/evidence path
  was invoked.
- No real approval or execution authority was issued.
- All test fixtures are synthetic and live under pytest `tmp_path`; synthetic
  bytes never become production evidence.
- Cumulative evaluator calls remain **104** (unchanged from Waves 14–21).
- Only repository file reads, hashing, JSON parsing, and temporary synthetic
  fixture construction occurred.

## Phase 1 results (preserved)

All Phase 1 checks passed (`phase1-check.txt`, `snapshot-check.txt`,
`wave21-manifest-check.tsv`).

- Wave 14–20 + Wave 21 baseline snapshot: 43 directories / 275 files
  (6,091,662 bytes), digest
  `d9209c0c120a2ed0558beb565b2ea393339e3c06a17ded5bbaa1594f225b28e1`;
  unchanged in Phase 2.
- The Phase 1 Wave 14–21 snapshot itself: 49 directories / 321 files
  (6,656,077 bytes), overall digest
  `56ebff732f9a1dafb5049818b21116ea35781b5d5aa3a1f715d071360d8232f1`,
  recorded in `evidence-integrity-snapshot.json` (SHA-256
  `0f05a26eba5915ae0bb8bbcb9be991b24803bd636f58cce78250a8dd75189578`).
  `snapshot_wave14_21_evidence.py --check` re-verified the 49-directory
  snapshot in Phase 2: `evidence_snapshot_unchanged: true`.
- Wave 14–19 subset still matches the frozen Wave 20 snapshot:
  `wave20_reference_matches: true`.
- Wave 21 evidence manifests are unchanged and every pinned row rehashes
  (`wave21_manifest_pins_ok: true`):

| Scope | Manifest | Rows | Manifest SHA-256 |
| --- | --- | ---: | --- |
| Wave 21 baseline | `r7-evidence/r7-wave21-baseline/FILE-SHA.tsv` | 511 | `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd` |
| Agent A | `r7-evidence/r7-wave21-agent-a-evidence-stages/FILE-SHA.tsv` | 9 | `960a51b88fc0061a60160fb4327630354cb2fa66663087ae47c8374b15e90972` |
| Agent B | `r7-evidence/r7-wave21-agent-b-runtime-stages/FILE-SHA.tsv` | 7 | `87872822549f0990ff7e3215fc294fed75dde4b90cf8b9fb8fbb3c708624e452` |
| Agent C | `r7-evidence/r7-wave21-agent-c-approval-dependency-qa/FILE-SHA.tsv` | 14 | `befa23194852bceed5c296cd755fff937cf1d2b43a0690278d8e89c19b5eb25e` |
| MAIN integration | `r7-evidence/r7-wave21-main-integration/FILE-SHA.tsv` | 6 | `a5205fc433c0eca5c277bcaa86abe4b5af84b95526c61540b4d0147050f6af66` |
| lifecycle | `r7-evidence/r7-sf1c-wave21-request-lifecycle/FILE-SHA.tsv` | 9 | `850866c0c281399ad8566a8d8a8201173715479fe6c7cabe37e11087fe34f05b` |

- Wave 21 baseline and Wave 22 baseline each verify **511/511** current-tree
  rows; both manifests have SHA-256
  `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`
  and are byte-identical (512 lines: header + 511 entries).

Phase 1 wrote no test, ran no pytest, and created no request package.

## Phase 2 source freeze and evidence pins

Frozen Wave 22 source/test hashes used by the independent tests:

| File | SHA-256 |
| --- | --- |
| `tools/r7/sf1c_wave22_request_lifecycle.py` | `03593a7513d9a49b22efdf9756b560c0d5178bc99edfb17ec461c4852250ea6d` |
| `tools/r7/sf1c_wave22_runtime_stage_contract.py` | `032935d2c21e2c090ecd084f57243edc399d9f37c0b831a45ca474b7b4484f8f` |
| `tools/r7/sf1c_wave22_evidence_runtime_mapping.py` | `d57ebba1c11fa1484239129e438d1d89e72adaa05d2b8069e49d0677afbabdea` |
| `tests/unit/test_r7_wave22_request_lifecycle.py` | `9073f0658f5c21852c591ab7dbde569e1952351ba88f48be8ce48e6e11820ca2` |
| `tests/unit/test_r7_wave22_runtime_stage_contract.py` | `064e03173c0404a9cf6f0db63ed4a8939b2e0ae0e0cfa8b092a7809fd3e83abf` |
| `tests/unit/test_r7_wave22_cross_stage_qa.py` | `0f336c7f9942c72c024772a96d06de5757f53423759f0e7eb78cd8645e4cbf4c` |

Wave 22 evidence manifests checked read-only from Agent C:

| Scope | Manifest SHA-256 | Rows checked | Result |
| --- | --- | ---: | --- |
| Wave 22 baseline | `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd` | 511 | all match |
| Agent A stage mapping | `82accc45e6bdf14917bdd5fb4c08f952b021e72058c91800e16f183e0aadcac8` | 6 | all match |
| Agent B runtime stage | `e9966faf080c1ec32490cc80b5a118eac4b5386555e94192b7e890847a5f56cc` | 6 | all match |
| Agent C (this directory) | see final `FILE-SHA.tsv` | all files except itself | all match |

Agent A's pinned inputs in its README/mapping were rechecked: the frozen
Wave 21 A tool (`92706653…`), Wave 22 B tool (`032935d2…`), Wave 21 Agent A
evidence report (`67a16ae5…`), Wave 19 closure criteria (`ee7868e2…`), and
both 511-row baseline manifests match the current tree. Recomputing Agent A's
mapping in memory produced `all_checks_passed: true`, **16/16** checks passed,
`direct_stage_conflict_count: 0`, `mapping_conflict_count: 0`,
`direct_pre_approval_claim_count: 0`, 16 evidence requirements, 22 runtime
components, 6 direct mapping pairs, 30 related non-direct pairs, and 10
disclosed related stage differences. The stored A validation report records
the same 16/16 result and counts.

## Phase 2 independent test results

New file: `tests/unit/test_r7_wave22_cross_stage_qa.py` (8 test functions,
11 collected cases because three functions are parameterized). No skips, no
xfails, no expected failures.

Commands and results:

```text
pytest -q tests/unit/test_r7_wave22_cross_stage_qa.py
  11 passed in 2.12s

pytest -q tests/unit/test_r7_wave22_request_lifecycle.py \
  tests/unit/test_r7_wave22_runtime_stage_contract.py
  59 passed in 2.70s

pytest -q tests/unit/test_r7_wave22_request_lifecycle.py \
  tests/unit/test_r7_wave22_runtime_stage_contract.py \
  tests/unit/test_r7_wave22_cross_stage_qa.py
  70 passed in 2.99s
```

Full output is captured in `test-run.log`. There are no current test failures.

### Requirement-to-test mapping

| Contract closure requirement | Independent test | Result |
| --- | --- | --- |
| Historical items 9, runtime components 22, pre-approval 12, deferred 10; `WORKER_REQUEST_MATERIALIZATION` is `REQUEST_GENERATION` and `required_for_pre_approval=false`; MAIN agrees with B constants | `test_wave22_worker_materialization_is_deferred_and_never_preapproval_gate` | PASS |
| Agent A mapping live validation has zero direct stage conflicts, zero mapping conflicts, expected counts/stage distribution, worker pair matches B, and its pinned source SHAs match the frozen tree | `test_agent_a_mapping_has_zero_stage_conflicts_and_agrees_with_b_and_main` | PASS |
| Synthetic pre-approval runtime evaluator verifies without requiring any worker request body; 12 required pre-approval components are met; worker body remains deferred | `test_synthetic_runtime_closure_verifies_without_worker_request_body` | PASS |
| Deferred components (`WORKER_REQUEST_MATERIALIZATION`, `RUNTIME_SESSION_RECEIPT`, `PRODUCT_CONTEXT_OUTPUTS`) cannot claim pre-approval `PASS`/`CLOSED`; rejection is semantic even with recomputed digests | `test_deferred_component_preapproval_pass_claim_is_rejected` (3 cases) | PASS |
| Historical readiness report PASS injection/tamper fails closed; 9 historical + 10 deferred items stay visible with `required_pre_approval_components_met=false` | `test_historical_readiness_pass_claim_and_tamper_fail_closed` | PASS |
| MAIN synthetic lifecycle can reach `READY_FOR_APPROVAL` from all generation conditions without approval, with no approval/execution authority and no approval-record file; `APPROVED`/`CONSUMED` cannot be generated or transitioned without approval evidence | `test_synthetic_main_lifecycle_reaches_ready_for_approval_without_approval` | PASS |
| Post-approval/deferred findings (`WORKER-REQUEST-001`, `PRODUCT-INTEGRATION-001`) injected into a pre-approval external evidence manifest are rejected; report stays `DRAFT_BLOCKED`; generation is blocked and creates no output directory | `test_main_rejects_deferred_finding_injected_into_preapproval_manifest` (2 cases) | PASS |
| Real repository default remains `DRAFT_BLOCKED`, no default request package exists, G6 remains unmet with missing external/runtime evidence, and approval/scoring gates stay `NOT_AUTHORIZED` | `test_real_repo_default_stays_draft_blocked_and_unauthorized` | PASS |

### Real-repository invariants

The real-repository assertions and post-test checks establish:

- `build_lifecycle_report(evidence_root=ROOT, ...)` is `DRAFT_BLOCKED`, with
  no request package at the default request output path
  (`r7-evidence/r7-sf1c-wave22-request` is absent).
- Unmet generation condition is
  `G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT`.
- External validation reports `MISSING_REAL_EXTERNAL_EVIDENCE` and runtime
  closure reports `MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE`.
- `approval_issued=false`, `execution_authorized=false`;
  `sf1c_execution_approval=NOT_AUTHORIZED` and
  `sf1c_real_scoring=NOT_AUTHORIZED`.
- The existing `r7-evidence/r7-sf1c-wave22-request-lifecycle` MAIN
  integration-evidence directory was read only and is not a request package
  generated by Agent C; Agent C did not create or modify it.
- No shared source/test/fixture/baseline or Wave 14–21 evidence file changed
  (final snapshot `--check` and baseline row rechecks pass).

## Reproduction and rechecks

```bash
pytest -q tests/unit/test_r7_wave22_cross_stage_qa.py
pytest -q tests/unit/test_r7_wave22_request_lifecycle.py \
  tests/unit/test_r7_wave22_runtime_stage_contract.py
python3 r7-evidence/r7-wave22-agent-c-cross-stage-qa/snapshot_wave14_21_evidence.py --check
python3 r7-evidence/r7-wave22-agent-c-cross-stage-qa/snapshot_wave14_21_evidence.py --baseline-check
```

`--check` verifies the saved 49-directory/321-file evidence snapshot; it does
not rehash mutable Wave 22 source against the Phase 1 baseline. The saved
snapshot JSON remains SHA-256
`0f05a26eba5915ae0bb8bbcb9be991b24803bd636f58cce78250a8dd75189578`.
`--baseline-check` rehashes the two 511-row baseline manifests against the
current tree (both still 511/511). Final check outputs are in
`phase2-check.txt`.

## Files in this directory

- `README.md` — this report (Phase 1 + Phase 2).
- `snapshot_wave14_21_evidence.py` — read-only evidence snapshot/check harness.
- `evidence-integrity-snapshot.json` — Phase 1 full 49-dir/321-file snapshot
  and historical baseline/evidence checks (preserved).
- `phase1-check.txt` — Phase 1 initial snapshot command output.
- `wave21-manifest-check.tsv` — Wave 21 A/B/C/MAIN/lifecycle/baseline and
  Wave 22 baseline manifest pins and row checks.
- `snapshot-check.txt` — Phase 1 snapshot `--check` output.
- `test-run.log` — Phase 2 pytest runs and captured results.
- `phase2-validation-report.json` — machine-readable Phase 2 validation
  summary, pins, counts, and invariants.
- `phase2-check.txt` — final Phase 2 snapshot/baseline/immutability recheck.
- `no-execution-statement.md` — Phase 1 + Phase 2 no-execution statement.
- `FILE-SHA.tsv` — final SHA-256/bytes/path manifest of this directory
  (self excluded, regenerated last).

## Limitations

This is static/contract and synthetic-fixture QA only. It does not establish
issuer authenticity, real external evidence validity, approval authority, or
scientific/experimental validity, and it intentionally performs no real
scoring, native, worker, CASF, docking, molecular, or evaluator execution.
