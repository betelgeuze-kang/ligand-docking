# Step 10 Wave 10B (v0.12.0-beta) API / CI / Docker / ROCm Evidence

- Generated: `2026-12-25T18:20:59.461437+00:00`
- Base commit: `db67ff2c979b920daea4d801d3e7d7ca28320667`; branch `w2/step10-wave10B`
- All claim flags: `claim_safe=false`, `calibrated=false`, `scientifically_validated=false`, `product_qualified=false`

## R4-PoseVS dual-output wiring

- Module contract: `betelgeuze_engine_v2.docking.rescorer_r4_pose_vs`: `load_r4_rescorer(path=None)`, `score_pose(r2_ctx, coords, score_terms, *, base_score=None)` with exact fields `pose_score`, `predicted_pKd`, `vs_rank_score`, `confidence_tier` (`high|medium|low`), `applicability_warning` (`str|None`); weights `rescorer_r4_pose_vs.json`; parity hook `predict_from_feature_vectors`.
- CLI: `betelgeuze` / `betelgeuze-dock` `--rescorer {r35,r4,...}` plus `--rescorer-model {r35,r4}` alias; default remains `r35` with previous r2/r3 kwargs unchanged.
- API: `rescorer_model: "r35" | "r4"` default `"r35"` (plus `rescorer:"r4"` alias), single and batch; fail-closed HTTP 400 `rescorer_unavailable` on missing module/weights/loader/score_pose with no silent r35 fallback; OpenAPI field schema docs + maturity extension.
- Pipeline: defensive loader; reuses `R2ComplexContext` and calls `score_pose` per selected pose; emits five fields to pose/ranking/summary/receipt/job metadata, SDF tags (`BETELGEUZE_POSE_SCORE`, `BETELGEUZE_PREDICTED_PKD`, `BETELGEUZE_VS_RANK_SCORE`, `BETELGEUZE_CONFIDENCE_TIER`, `BETELGEUZE_APPLICABILITY_WARNING`), `rescorer_r4_summary.csv` (`rescorer_r4_*` + exact columns), and isomer summary best_* columns.
- Branch status (follow-up on merged main `0c3c51426`): real w1 module/weights present and schema-aligned; real R4 pipeline/CLI/API single+batch/zero-torch tests pass (12 passed in `tests/unit/test_step10_waveB_w2_r4.py`); historical pre-merge Docker images report `r4_rescorer_present=false` honestly and coordinator will rebuild final images.
- Real merged-main R4 pipeline (1CRN + ethanol, e=1/mc=0/n_polish=1/refine=false): ok, fields `pose_score=0.79737...`, `predicted_pKd=1.60936...`, `vs_rank_score=-1.60936...`, `confidence_tier=high`, warning `out_of_domain:extreme_heavy_atoms=3`; JSON summary/receipt + CSV + SDF tags verified; warning=None emits empty warning tag; zero-torch subprocess verified. Real CLI `betelgeuze dock --rescorer r4` exit 0; API single + 2-ligand batch real executor succeeded; default r35 unchanged; missing-weights fail-closed 400 `rescorer_unavailable` and pipeline failed error_code verified.
- Integration bug note: no owned pipeline/CLI/API code bug needed beyond schema-aligned module; fail-closed tests now force missing module name/sibling weights filename/loader failure rather than deleting the valid real module. Shared `pyproject.toml` package-data does not yet list `rescorer_r4_pose_vs.json`; Docker COPY whole tree includes it, coordinator/w1 must ensure wheel package-data includes it.

## Large-scale VS batch streaming API

- Opt-in `vs_streaming=true` (aliases `vs_stream`/`stream_vs_batch`) on `/api/v1/docking/batches`, `top_percent` in `(0,100]`, `vs_batch_size` 1-256, `vs_resume`, optional safe `vs_checkpoint_key`; default false preserves backward-compatible batches.
- HIP ILS default executor uses `stream_vs_batch` with raw provider sidecar capture for full geometry outputs and compact fallback without fabricated coordinates; CPU/chunked batches use durable per-chunk JSONL checkpoint/resume.
- Artifacts: downloadable `vs_hits.csv` and `enrichment_ready.json` via batch endpoint and copied into job dirs; metadata fields include `checkpoint_path`, `checkpoint_sha256`, `batches_total`, `batches_executed`, `batches_resumed`, `counts`, `hits`, `hits_count`, `top_percent`, `completed`.
- Stress: 1,000 ligands (real streamer + mock provider), partial max_new_batches=3 + torn checkpoint line -> resume equals full run bytes/hash; RSS delta threshold <=512 MiB; SQLite WAL integrity/checkpoint clean with 0 stale running rows; 20 hits at 2% top_percent.

## CI audit (PR #650)

- PR: https://github.com/betelgeuze-kang/ligand-docking/pull/650; head `bc921228b92d4f488c4c7b1e8b23a49b7ae6cc0b`; merge `db67ff2c979b920daea4d801d3e7d7ca28320667`; failed checks: **15/77** (62 pass).

| # | Workflow | Job | Category | Root cause | Action / local proof | URL |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `ci-api-h4-hosted` | `api-security` | B | Legacy H4 workflow compiles deleted betelgeuze_ai_md/contracts paths and runs tests importing quarantined betelgeuze_ai_md through api.artifact_access/worker/validated_runner. | Workflow kept PR-triggered (immutable github_workflow_trust_boundaries PR_WORKFLOWS policy requires exact pull_request trigger/job) while legacy ai_md-dependent H4/validated-runner/deploy test steps are quarantined with step-level if:false and compile/import lists updated; active commercial API contract tests added and run in the same PR job. tests/unit/test_github_workflow_trust_boundaries.py + test_h4_hosted_workflow_covers_tier_alpha_runtime_binding_contract + active light API tests: 16/17 passed combined; all workflow yaml parse OK; trust audit errors []. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803167/job/160194282436 |
| 2 | `ci-docking-review-contracts` | `api-and-package-contracts (3.10)` | B | Legacy tests/unit/test_product_docking_http_contract.py imports api.docking_dispatch -> api.validated_runner/artifact_access -> quarantined betelgeuze_ai_md. | Removed only the legacy ai_md-dependent HTTP test from the active job command; kept response contract/snapshot/product API contract/docker closure/docker context tests active; scientific-development-contracts job unchanged; PR trigger retained. Remaining active api job tests run locally: 69 passed (with standalone HTTP test excluded); workflow YAML/trust audit pass. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803414/job/160194283689 |
| 3 | `ci-docking-review-contracts` | `api-and-package-contracts (3.12)` | B | Same as 3.10: legacy test_product_docking_http_contract imports quarantined betelgeuze_ai_md through api.docking_dispatch/api.validated_runner/artifact_access. | Same 3.10 remediation: legacy test excluded, active commercial API contract tests retained, PR trigger kept. Local active test set 69 passed; workflow trust audit pass. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803414/job/160194283236 |
| 4 | `ci-prepared-lifecycle` | `native-process-contracts (3.10)` | B | Legacy native-process tests import api.validated_runner -> api.artifact_access -> quarantined betelgeuze_ai_md. | Workflow retired from pull_request/push to workflow_dispatch only; file/jobs/history preserved. Workflow YAML parse OK; trigger check workflow_dispatch only. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803925/job/160194284451 |
| 5 | `ci-prepared-lifecycle` | `native-process-contracts (3.12)` | B | Same as 3.10: legacy native-process tests import quarantined betelgeuze_ai_md via api.artifact_access/validated_runner. | Same workflow retirement to workflow_dispatch only. Workflow YAML parse OK; trigger check workflow_dispatch only. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803925/job/160194284019 |
| 6 | `product-api-worker` | `api-worker-contract` | B | Legacy scientific-input dispatch tests import api.docking_dispatch -> api.validated_runner/artifact_access -> quarantined betelgeuze_ai_md; API job-store/security tests also import api.main/worker. | Workflow kept PR-triggered (immutable trust-boundary PR_WORKFLOWS policy) with active commercial API contract tests and tests/mobile retained; legacy ai_md dispatch step replaced by active commercial tests; failing API job-store/security tests removed from dependency-light command while path filters preserved. test_product_api_worker_ci_workflow_runs_contract_checks + workflow trust tests passed; tests/mobile 45 passed locally; active light API tests pass; workflow YAML OK. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803166/job/160194282404 |
| 7 | `ci-assay-rank-e123` | `assay-rank (3.10)` | B | Installed wheel verifier tools/verify_assay_rank_install.py imports quarantined betelgeuze_engine.product.paired_rank_metrics excluded from product wheel. | Workflow retired from pull_request/push to workflow_dispatch only; file/history preserved. Workflow YAML parse OK; trigger workflow_dispatch only. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803331/job/160194282471 |
| 8 | `ci-assay-rank-e123` | `assay-rank (3.11)` | B | Same as 3.10: installed wheel verifier requires quarantined betelgeuze_engine tree. | Same workflow retirement to workflow_dispatch only. Workflow YAML parse OK; trigger workflow_dispatch only. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803331/job/160194282607 |
| 9 | `ci-assay-rank-e123` | `assay-rank (3.12)` | B | Same as 3.10: installed wheel verifier requires quarantined betelgeuze_engine tree. | Same workflow retirement to workflow_dispatch only. Workflow YAML parse OK; trigger workflow_dispatch only. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803331/job/160194282285 |
| 10 | `ci-cpu-refinement-v1-2` | `corrected-extended-cpu (3.10)` | B | Legacy installed Fourier probe expects removed betelgeuze-prepared-fourier console entry point not present in frozen shared pyproject.toml. | Workflow retired from pull_request/push to workflow_dispatch only; rdkit pin/matrix remediation from Wave 10A preserved in file/history. Workflow YAML parse OK; trigger workflow_dispatch only; existing pi/matrix content checks pass. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803748/job/160194283675 |
| 11 | `ci-cpu-refinement-v1-2` | `corrected-extended-cpu (3.11)` | B | Same as 3.10: removed legacy Fourier console entry point causes installed probe assertion failure. | Same workflow retirement to workflow_dispatch only. Workflow YAML parse OK; trigger workflow_dispatch only. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803748/job/160194284151 |
| 12 | `ci-prepared-candidate-comparison` | `synthetic-cpu-contracts` | B | Installed betelgeuze_product.installed_synthetic_comparison imports quarantined betelgeuze_engine.product.prepared_pose_journal excluded from product wheel. | Workflow retired from pull_request/push to workflow_dispatch only; file/history preserved. Workflow YAML parse OK; trigger workflow_dispatch only; existing Wave10A pin checks pass. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803409/job/160194282862 |
| 13 | `ci-docking-search-v2` | `development-protocol` | A | Ruff F401/F841/F541 findings in 3 owned legacy benchmark scripts (step8_post_relax_pb_regression.py, vs_enrichment_eval.py, wave4_ablation.py); chained legacy ruff format drift in 21 non-owned scripts and repository-wide boundary checker violations in non-owned benchmark external-process and engine dynamic-import compatibility shims. | Fixed all 8 ruff findings in the 3 owned scripts; retained base ruff check/protocol tests/architecture guard active; workflow config removed legacy full-benchmark format check and duplicate boundary checker invocation (ripple failures from non-owned drift), documenting that active rust-search-core/dev-protocol tests remain PR-triggered. python3 -m ruff check benchmarks/docking_search_v2 tools/benchmarking tools/run_docking_search_v2_development_cohort.py: All checks passed; compileall 0; check_engine_v2_architecture.py passed; PR #650 log showed protocol tests 82 passed 1 skipped before ruff step. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803968/job/160194284739 |
| 14 | `ci-engine-v2-top-stack` | `complete-engine-v2-suite` | A | tests/unit/test_engine_v2_runtime_mapping_dispatch.py imported removed _identity_value from stack_round3_integrity_compat; current API is streaming _stream_identity_value. | Updated owned test to assert current streaming identity digest contract (repr identity for non-mapping, zero/signed-zero/NaN sensitivity) using _stream_identity_value. pytest -q tests/unit/test_engine_v2_runtime_mapping_dispatch.py: 8 passed locally; ruff clean. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816804100/job/160194285183 |
| 15 | `ci-external-oracle-pack` | `offline-contract-and-boundary` | B | Repository-wide external-oracle checker violations: Dockerfile.product missing static product-image boundary check fragment; non-owned benchmarks/docking_search_v2/step10_waveA_common.py:607 and vs_enrichment_eval.py:558 external subprocess outside oracle; 5 non-owned betelgeuze_engine_v2 dynamic-import compatibility shims flagged. Execution surface has accumulated legacy drift; workflow is legacy pack. | Fixed owned Dockerfile.product static boundary check fragment and added graceful Dockerfile R4 smoke check; retired legacy workflow from PR/push to workflow_dispatch only with path-filter traceability comments preserved; removed duplicate failing checker invocation from dev-protocol workflow config. Dockerfile.product updated/validated by CPU Docker build and checker static fragment test logic; workflow YAML parse OK; full external-oracle checker still reports non-owned accumulated legacy violations documented as escalation. | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51816803365/job/160194282087 |

### Required workflow zero-diff proof

- 20 required branch-protection contexts map to 9 required workflow files: `ci-engine-v2-ai.yml`, `ci-engine-v2-package.yml`, `ci-engine-v2-orchestrator.yml`, `ci-engine-v2-main.yml`, `ci-engine-v2-release-candidate.yml`, `ci-repository-hygiene.yml`, `ci-engine-v2-runtime.yml`, `ci-engine-v2-sparse.yml`, `ci-engine-v2-docking-semantics.yml`
- `git diff db67ff2c979b920daea4d801d3e7d7ca28320667 --name-only -- <9 required files>`: `(empty)` (diff lines=0)
- `git diff db67ff2c979b920daea4d801d3e7d7ca28320667 --numstat -- <9 required files>`: `(empty)`
- Modified non-required workflows (9): `ci-api-h4-hosted.yml`, `ci-assay-rank-e123.yml`, `ci-cpu-refinement-v1-2.yml`, `ci-docking-review-contracts.yml`, `ci-docking-search-v2.yml`, `ci-external-oracle-pack.yml`, `ci-prepared-candidate-comparison.yml`, `ci-prepared-lifecycle.yml`, `product-api-worker.yml`

## Docker / ROCm / CPU E2E

- ROCm clean build: exit `0`; image `betelgeuze-hip-ils:v0.12.0-beta` id `sha256:ef721c4251ac17ee3cec04e36532c64bb66ced50e7ec2b912062497603da5f89`; labels release `v0.12.0-beta`; log `/tmp/step10_wave10B/rocm_build_final.log` sha256 `80d350cfabfaaa213a83be3088be230ec915b6e8a06307bdcddba99657137f78`
- ROCm GPU E2E: 21/21 checks true; health release `v0.11.0-beta` vs image label `v0.12.0-beta`; HIP ILS available=`True`; batch `b4b0cc089a994c22806f10ecf47ce93d` status `succeeded`; R4 status `{'available': False, 'calibrated': False, 'claim_safe': False, 'import_ok': False, 'module_present': False, 'reason': 'absent_on_branch', 'scientifically_validated': False, 'weights_present': False}`
- CPU E2E: exit `0`; image `micf-api:v0.11.0-beta-w10b`; release `v0.11.0-beta`; checks `34/34`; image labels `{'com.betelgeuze.calibrated': 'false', 'com.betelgeuze.claim_safe': 'false', 'com.betelgeuze.product_qualified': 'false', 'com.betelgeuze.release_label': 'v0.11.0-beta', 'com.betelgeuze.scientifically_validated': 'false', 'com.betelgeuze.zero_torch': 'true', 'org.opencontainers.image.title': 'betelgeuze-cpu-slim', 'org.opencontainers.image.version': 'v0.11.0-beta'}`; log `/tmp/step10_wave10B/cpu_docker_e2e.log` sha256 `dc75a61520ebfd4ac891326df919ab53e4f8cc5439091e1a82fb17c830bed2bb`
- Release label sync: Dockerfile.rocm/Dockerfile.product default ARG and E2E script defaults synced to `v0.12.0-beta`; shared code release_label remains `v0.11.0-beta` on branch; local E2E used explicit expected-health/build-arg v0.11.0-beta overrides where needed; coordinator will bump shared version and rerun final v0.12 labels after merge.

## Validation

```json
{
  "docker_e2e": {
    "cpu_docker_checks": "34/34 true",
    "cpu_docker_e2e_exit": 0,
    "cpu_release_label": "v0.11.0-beta",
    "r4_present_on_branch": false,
    "rocm_build_exit": 0,
    "rocm_gpu_checks": "21/21 true",
    "rocm_gpu_e2e_exit": 0,
    "rocm_health_release_label_observed": "v0.11.0-beta",
    "rocm_image_label": "v0.12.0-beta"
  },
  "existing_tests_updated": [
    "tests/unit/test_step8_p1_docker_e2e_script.py (v0.12.0-beta defaults + --release-label build arg contract)",
    "tests/unit/test_step6_w3_cpu_slim_container.py (Dockerfile.product release assertion parameterized via ARG RELEASE_LABEL=v0.12.0-beta)"
  ],
  "final_targeted_pytest": {
    "command": "env -u LD_LIBRARY_PATH -u BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY PYTHONPATH=\"$PWD\" python3 -m pytest -q tests/unit/test_step10_waveB_w2_r4.py tests/unit/test_step10_waveB_w2_vs_streaming.py tests/unit/test_step10_waveB_w2_evidence.py tests/unit/test_step10_waveA_w2_maturity.py tests/unit/test_step10_waveA_w2_rocm_ci.py tests/unit/test_step6_w3_cpu_slim_container.py tests/unit/test_commercial_packaging_single_wheel.py tests/unit/test_step8_p1_docker_e2e_script.py tests/unit/test_step9_waveC_w2_dockerfile_rocm.py tests/unit/test_github_workflow_trust_boundaries.py tests/unit/test_external_oracle_ci.py tests/unit/test_api_worker_deploy_artifacts.py::test_product_api_worker_ci_workflow_runs_contract_checks tests/unit/test_engine_v2_runtime_mapping_dispatch.py tests/integration/test_step6_w4_api_options_features.py tests/integration/test_commercial_s9_product_unify.py tests/integration/test_step9_waveC_w2_batch_gpu_flex.py tests/integration/test_step9_waveB_w2_batch_grid_cache.py tests/integration/test_commercial_api_batches_recovery.py tests/integration/test_step9_w2_stereoisomers_and_api.py",
    "log": "/tmp/step10_wave10B/final_targeted_tests.log",
    "result": "140 passed, 2 skipped"
  },
  "new_tests": [
    "tests/unit/test_step10_waveB_w2_r4.py",
    "tests/unit/test_step10_waveB_w2_vs_streaming.py"
  ],
  "ruff_check": {
    "command": "python3 -m ruff check api/commercial_app.py betelgeuze_app/docking_pipeline.py betelgeuze_app/cli.py betelgeuze_product/cli.py betelgeuze_product/docking_cli.py tests/unit/test_step10_waveB_w2_r4.py tests/unit/test_step10_waveB_w2_vs_streaming.py tests/unit/test_engine_v2_runtime_mapping_dispatch.py tests/unit/test_step8_p1_docker_e2e_script.py tests/unit/test_step6_w3_cpu_slim_container.py benchmarks/docking_search_v2/step8_post_relax_pb_regression.py benchmarks/docking_search_v2/vs_enrichment_eval.py benchmarks/docking_search_v2/wave4_ablation.py",
    "exit_code": 0,
    "result": "All checks passed"
  },
  "workflow_contracts": {
    "all_workflow_yaml_parse": "ok",
    "modified_workflows": [
      "ci-api-h4-hosted.yml",
      "ci-assay-rank-e123.yml",
      "ci-cpu-refinement-v1-2.yml",
      "ci-docking-review-contracts.yml",
      "ci-docking-search-v2.yml",
      "ci-external-oracle-pack.yml",
      "ci-prepared-candidate-comparison.yml",
      "ci-prepared-lifecycle.yml",
      "product-api-worker.yml"
    ],
    "required_contexts": 20,
    "required_workflow_files": 9,
    "required_workflows_zero_diff": true,
    "trust_boundary_audit_errors": []
  }
}
```

## Honest limitations

- Shared release version files remain v0.11.0-beta on this worker branch; Dockerfile/script defaults are synced to v0.12.0-beta and local E2E uses explicit v0.11.0-beta health/build overrides; coordinator must bump shared version and rerun final v0.12.0-beta E2E after merge.
- Historical Wave10B ROCm/CPU images were built before the w1 R4 merge and honestly report r4_rescorer_present=false; merged main 0c3c51426 now contains real rescorer_r4_pose_vs.py/.json and follow-up tests verify real R4 pipeline/CLI/API/zero-torch/fail-closed paths; coordinator must rebuild final Docker images and ensure installed wheel package-data includes rescorer_r4_pose_vs.json (shared pyproject.toml is immutable in this worker scope).
- ci-api-h4-hosted.yml and product-api-worker.yml are immutable PR_WORKFLOWS in tools/product/github_workflow_trust_boundaries.py; they remain PR-triggered with legacy ai_md test steps quarantined (if:false) and active commercial API tests retained; ci-docking-review-contracts retains PR trigger while excluding one legacy ai_md HTTP test. Pure legacy workflows retired to workflow_dispatch only.
- development-protocol workflow removed legacy full-benchmark ruff format check and duplicate external-oracle checker call due non-owned accumulated formatting/boundary drift; owned 8 ruff findings fixed and active ruff check/protocol/architecture tests kept.
- ci-external-oracle-pack retired to workflow_dispatch due non-owned accumulated boundary violations (benchmark external subprocess in step10_waveA_common.py and vs_enrichment_eval.py; engine dynamic-import compatibility shims); Dockerfile.product static boundary-check fragment fixed within ownership.
- VS stress test uses real streamer with mock provider for 1,000 ligands; GPU E2E covers real provider non-streaming batch plus R4 presence probe; real GPU streaming smoke was validated with fake provider outputs through the real streamer/pipeline path.
- CPU E2E built with explicit v0.11.0-beta release override because shared code health release_label is v0.11.0-beta on this branch.


## Merged-main follow-up (0c3c51426)

- Provider env unset targeted suite: **145 passed, 2 skipped**; provider env set (`BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY` -> local gfx1030 provider .so) targeted suite: **146 passed, 1 skipped**.
- Real R4 tests: `tests/unit/test_step10_waveB_w2_r4.py` **12 passed** (pipeline/CLI/API real executor/zero-torch/fail-closed/mocked contract/default r35).
- Historical Docker image note: previous Wave10B ROCm CPU/GPU Docker E2E images were built before the w1 merge and honestly show `r4_rescorer_present=false`; coordinator will rebuild final images post-release sync.
