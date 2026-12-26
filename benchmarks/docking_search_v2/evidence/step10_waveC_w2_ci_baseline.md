# Step 10 Wave 10C Phase A W2 — PR #651 Residual CI Baseline Audit

- Generated: `2026-12-26T01:51:12.471504+00:00`
- Base SHA: `cb5696f42f94fa0f7bfac2c88fac033a999ac710`; worker commit SHA: `527ca9606ad1fc65d700218350e333eefd6e313e`; branch `w2/step10-wave10C-phaseA`
- All claim flags: false (`claim_safe`, `calibrated`, `scientifically_validated`, `scientific_validity_green`, `product_qualified`)

## PR #651 residual failing job

- PR: https://github.com/betelgeuze-kang/ligand-docking/pull/651
- Job `complete-engine-v2-suite` id `160372749072`, node_id `CR_kwDOSKl3R88AAAAlVvXzEA`, run `51872491024`, head `a4e7cd4199f8d4474aa739d71fa922e497438553`
- URL: https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51872491024/job/160372749072
- Result: failure; `2 failed, 2254 passed, 1226 skipped in 945.42s`; failed step `Run complete Engine v2 unit suite (step 7)`
- Logs: `/tmp/step10_wave10C/job160372749072.json`, `/tmp/step10_wave10C/pr651_complete_engine_failed.log`

## Failure 1 — PR 484 predecessor workflow frozen-object check

- Test node ID: `tests/unit/test_engine_v2_native_particle_mesh_ewald_composite_dynamics_rust_reciprocal_provider_validated_nonempty_input_soa_binding_v1.py::test_exact_profile_manifest_and_contracts`
- Exception: `ValueError: PR 484 predecessor workflow is not the exact frozen-object transform`
- Trace: test line 18 -> verifier:962 `require_contracts` -> verifier:953 `require_workflow_contract` -> verifier:598 fail -> verifier:214 raise.
- Root cause: verifier compares checked-out predecessor workflow `.github/workflows/ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-validated-nonempty-input-soa-binding.yml` byte-for-byte to frozen PR484 transform (77,431 bytes/642 lines with `pull_request`+`push` 258-path triggers); checkout is 9,809 bytes/124 lines dispatch-only retirement stub.
- Trigger: **Wave 10A workflow retirement** in `db67ff2c9` (Release v0.11.0-beta, PR #650) replaced frozen file. Wave 10B did not touch this workflow; base `cb5696f42` has same 9,809-byte stub; `cabe01deb` had 77,431 bytes.
- Local repro: `env -u LD_LIBRARY_PATH PYTHONPATH="$PWD" python3 -m pytest -q ...::test_exact_profile_manifest_and_contracts` -> same failure.
- Owner action (outside w2 scope): engine-v2 verifier/workflow owner must restore exact frozen workflows or explicitly update frozen-object lineage for Wave10A retirement.

## Failure 2 — installed native preload OSError test + runtime impact

- Test node ID: `tests/unit/test_engine_v2_native_preload.py::test_installed_native_preload_oserror_is_fatal_and_not_retried`
- Exception: `AssertionError: assert 0 != 0`; subprocess `import betelgeuze_engine_v2` returned 0.
- Root cause: eager fatal native preload in `betelgeuze_engine_v2/__init__.py` (PR #303 `a03ded315`) was removed by lazy-init refactor `a4af538be` (v0.5.0-beta PR #646); package import never imports native. Surfaced after Wave10B fixed earlier `_identity_value` suite failure.
- Independent reproduction with fake `betelgeuze_engine_v2_native.py` raising `OSError("synthetic qualified HIP preload failure")` + import-count marker:
  - `import betelgeuze_engine_v2`: rc 0, marker **absent** (no preload attempt; OSError silently invisible at package import).
  - `doctor --json`: rc 0, `healthy=True`, native `available=false/status=error/detail=import failed: OSError...`, `rust_native_cpu_available=false`.
  - `capabilities`: rc 0, marker absent.
  - CLI `betelgeuze dock ... --rescorer off` fast: rc 1, status failed, error `OSError: synthetic qualified HIP preload failure` -> **fail closed**.
  - API `/api/v1/health`: `status=ok`, `native_rust_cpu=false`, `hip_ils=false`, `executor_available=true`; job submission -> job `status=failed`, error `OSError...` -> **docking fails closed**, readiness remains ok/healthy.
- Verdict: execution fails closed with no CPU fallback; package import/preload contract violated and readiness health degraded gap; owner action in non-owned engine init/health policy required.

## Wave 10B action separation (15 non-required failures)

Reference: `benchmarks/docking_search_v2/evidence/step10_waveB_api_ci_docker.json` (commit `c48cdd2134134ab4df06ba3799b029c1799ca991`, merged in `596e93940`).

| Category | Count | Workflows/jobs |
| --- | --- | --- |
| Active fixes (A) | 2 | development-protocol (owned 8 ruff fixes + workflow config drift); complete-engine-v2-suite (owned test update) |
| Pure quarantined workflow_dispatch (B) | 9 jobs / 5 workflows | ci-assay-rank-e123 (3), ci-cpu-refinement-v1-2 (2), ci-prepared-lifecycle (2), ci-prepared-candidate-comparison (1), ci-external-oracle-pack (1) |
| Hybrid PR-active policy-protected (B) | 4 jobs / 3 workflows | ci-api-h4-hosted (1), product-api-worker (1), ci-docking-review-contracts (2): legacy ai_md steps/tests quarantined, active commercial API tests retained |

Actual workflow diffs vs Wave10B base `db67ff2c9` (9 files): ci-api-h4-hosted.yml, ci-assay-rank-e123.yml, ci-cpu-refinement-v1-2.yml, ci-docking-review-contracts.yml, ci-docking-search-v2.yml, ci-external-oracle-pack.yml, ci-prepared-candidate-comparison.yml, ci-prepared-lifecycle.yml, product-api-worker.yml.

## Required workflow zero-diff proof

- 20 required contexts map to 9 required workflow files; `git diff cb5696f42f94fa0f7bfac2c88fac033a999ac710 --name-only -- <9 required workflow files>` = empty (0 lines); current branch workflow changes: none.

## Limitations

- Both residual PR #651 failures outside w2 ownership; w2 did not edit engine package/verifier/workflows/existing tests.
- ci-fail-1 requires verifier/workflow owner decision.
- ci-fail-2 requires engine/readiness owner action despite fail-closed docking execution.

- Evidence initial commit SHA: `9276bf174967434aa9a73256dc85aee0be205662` (worker commit `527ca9606ad1fc65d700218350e333eefd6e313e`; final evidence record commit recorded in `/tmp/step10_wave10C/gpu_slot3_receipt.json`).
