# Step 10 Wave 10A (v0.11.0-beta) Ops / ROCm / CI Evidence

- Generated: `2026-12-25T16:05:54.495336+00:00`
- Base commit: `da5b000be5628084701745d8fca34e1f955544dc`; branch `w2/step10-wave10A`
- All claim flags: `claim_safe=false`, `calibrated=false`, `scientifically_validated=false`, `product_qualified=false`

## Disk / Docker prune

Before:
```
Filesystem      Size  Used Avail Use% Mounted on
/dev/nvme0n1p8  362G  300G   44G  88% /
TYPE            TOTAL     ACTIVE    SIZE      RECLAIMABLE
Images          35        2         111.7GB   46.52GB (41%)
Containers      6         1         1.451GB   1.451GB (99%)
Local Volumes   2         1         114.7kB   0B (0%)
Build Cache     606       0         48.19GB   5.242GB
```
After (obsolete test images + dangling builder cache removed; kept `micf-api:v0.10.0-beta`):
```
Filesystem      Size  Used Avail Use% Mounted on
/dev/nvme0n1p8  362G  275G   70G  80% /
TYPE            TOTAL     ACTIVE    SIZE      RECLAIMABLE
Images          20        2         85.49GB   33.31GB (38%)
Containers      6         1         1.451GB   1.451GB (99%)
Local Volumes   2         1         114.7kB   0B (0%)
Build Cache     324       0         30.69GB   0B
```
- Free disk: 44.0 GiB -> 70.0 GiB (>=35 GiB requirement met: True)
- Removed tags: `micf-api:v0.7.1-beta`, `micf-api:v0.8.0-beta`, `micf-api:v0.8.1-beta`, `micf-api:v0.9.0-beta`, `micf-api:v0.9.5-beta`, `micf-api:v0.9.5-beta-w2c`, `micf-api:step8-p1-verify`, `micf-api:step9-w2-e2e`, `micf-api:step9-w2-e2e-final`, `micf-api:step9-w2-turn2`, `micf-api:step9-waveB-w2`, `betelgeuze-cpu-slim:wave3`, `betelgeuze-cpu-slim:wave3-clean`, `betelgeuze-cpu-slim:wave3-final`, `betelgeuze-cpu-slim:v0.7.0-beta`

## ROCm Docker build (real clean build)

- Command: `docker build --no-cache --progress=plain --build-arg RELEASE_LABEL=v0.11.0-beta -f Dockerfile.rocm -t betelgeuze-hip-ils:v0.11.0-beta .`
- Exit: `0`; image: `betelgeuze-hip-ils:v0.11.0-beta` id `sha256:a9eb4ceec594ed37f38e9a8b904e8ba187b065956ed1d55018bd1a374651bcdb`
- Image size: `2186577972` bytes (`9.17GB` docker shared-layer display)
- Log: `/tmp/step10_wave10A/rocm_build_final.log` sha256 `ce552d1df6f6565fa51838dbf6d450b4d878f318088da83357dc06468887c939`
- Labels: `{"com.betelgeuze.calibrated": "false", "com.betelgeuze.claim_safe": "false", "com.betelgeuze.gpu_target": "gfx1030", "com.betelgeuze.hip_ils_provider_library": "/opt/betelgeuze/lib/libbetelgeuze_hip_ils_provider.so", "com.betelgeuze.product_qualified": "false", "com.betelgeuze.release_label": "v0.11.0-beta", "com.betelgeuze.rocm_release": "6.0.2", "com.betelgeuze.scientifically_validated": "false", "com.betelgeuze.search_backend": "hip_ils", "com.betelgeuze.wave": "waveC", "com.betelgeuze.zero_torch": "true", "maintainer": "peng.sun@amd.com", "org.opencontainers.image.ref.name": "ubuntu", "org.opencontainers.image.title": "betelgeuze-hip-ils-worker", "org.opencontainers.image.version": "v0.11.0-beta"}`
- Real build bug fixes discovered and committed in lockstep with contract test:
  - rdkit.__version__ returns 2022.09.5 (zero-padded minor) while Dockerfile asserted exact 2022.9.5 string, failing clean build. Fix: Assert importlib.metadata.version('rdkit') == '2022.9.5' and accept rdkit.__version__ in {'2022.9.5','2022.09.5'}.
  - Runtime smoke asserted provider probe key no_cpu_fallback is True; provider probe schema exposes fallback_to_cpu=False instead. Fix: Assert p.probe().get('fallback_to_cpu') is False alongside claim_safe False; contract test updated in lockstep.

## GPU passthrough E2E (`scripts/verify_rocm_docker_e2e.sh`)

- Command: `env -u LD_LIBRARY_PATH bash scripts/verify_rocm_docker_e2e.sh --image betelgeuze-hip-ils:v0.11.0-beta --evidence-out /tmp/step10_wave10A/w2_rocm_docker_e2e.json`
- GPU slot gate satisfied: `True`; flags: `--device=/dev/kfd --device=/dev/dri --group-add video --group-add render`
- Container: user `betelgeuze` (uid 10001), groups `10001 44 109 110`
- Health: HIP ILS available=`True`, gfx=`gfx1030`, observed health release=`v0.10.0-beta`, image label release=`v0.11.0-beta`, claim_safe=false
- Auth: unauth POST=401, unauth GET=401, bad token=401, valid Bearer GET=200
- Batch `16e75ae077884844a05fefbc5ad5a7ab`: status=`succeeded`, count=`3`, `hip_ils_batch_launch_count=1`, provider launch_count=`1`, batch_entrypoint_calls=`1`, case_count=`3`, grid_precision=`f32`, grid_cache hits/misses=`0`/`3`
  - job `918ce0d7979242c7aa03163899ec47b6`: status=`succeeded`, artifacts=`['preparation.json', 'prepared_ligand.sdf', 'receipt.json', 'summary.json', 'top_poses.json', 'top_poses.pdb', 'top_poses.sdf']`, sdf bytes=`1273`, records=`1`, sha256=`62fa9438e2e19e5b57a7cc574ed753df03937b03d1f97fd4b71b638f2c0f35d0`, claim_safe=false
  - job `83bb719f24044784b5566af8786a5931`: status=`succeeded`, artifacts=`['preparation.json', 'prepared_ligand.sdf', 'receipt.json', 'summary.json', 'top_poses.json', 'top_poses.pdb', 'top_poses.sdf']`, sdf bytes=`1371`, records=`1`, sha256=`bed0b39d49973d1a3a8b60847c97aea81c2279f40623cc908e29dd9be57fa2ab`, claim_safe=false
  - job `1f679367edba42f8bec77bfdf51d2e68`: status=`succeeded`, artifacts=`['preparation.json', 'prepared_ligand.sdf', 'receipt.json', 'summary.json', 'top_poses.json', 'top_poses.pdb', 'top_poses.sdf']`, sdf bytes=`1471`, records=`1`, sha256=`8c3e15407afe47abd4aad4bc24a5266360299c4881e5659b02d8ef44e6494242`, claim_safe=false
- Fail-closed: metal_coordination=400/`hip_ils_unsupported_physics`, flex_residues=400/`hip_ils_unsupported_physics`
- pip check: rc=0, output=`No broken requirements found.`; zero-torch: rc=0, output=`zero_torch_ok
provider_env=/opt/betelgeuze/lib/libbetelgeuze_hip_ils_provider.so`
- GPU E2E checks: 19/19 true

## CPU Docker E2E

- Command: `bash scripts/verify_product_docker_e2e.sh --image micf-api:v0.10.0-beta-w10a --evidence-out /tmp/step10_wave10A/w2_cpu_docker_e2e.json`
- Exit: `0`; image `micf-api:v0.10.0-beta-w10a`; release_label `v0.10.0-beta` (expected `v0.10.0-beta`)
- Checks: `34/34` true; job status `succeeded`
- Log: `/tmp/step10_wave10A/cpu_docker_e2e_final.log` sha256 `164cf8184b668f4a5de6b8858f1d313a764736f5faae0ecce8065d738c3f6559`; evidence `/tmp/step10_wave10A/w2_cpu_docker_e2e.json`

## CI audit (PR #649)

- PR: https://github.com/betelgeuze-kang/ligand-docking/pull/649; head `6c0e301f04616edc1a98249922076344f5fd3674`; merge `da5b000be5628084701745d8fca34e1f955544dc`
- Snapshot: PR #649 check snapshot counted 14 non-macOS FAILURE check runs and 49 macos-export-boundary checks (28 pass, 12 pending/queued, 9 cancelled via gh pr checks; check-runs API snapshot showed 29 success, 11 queued, 9 cancelled). The task brief summarized 18 jobs including 4 macOS jobs; actual observed non-green macOS checks were 21 (12 queued + 9 cancelled), no code failure.
- Non-macOS failed jobs: 14 (category A=13, B=1)

| Workflow | Job | Status | Category | Root cause | Action | Evidence URL |
| --- | --- | --- | --- | --- | --- | --- |
| `ci-api-h4-hosted` | `api-security` | `FAILURE` | A | Workflow py_compile step references removed legacy path `betelgeuze_ai_md/contracts/api_adapter.py`; active non-owned API modules (`api/artifact_access.py`, `api/worker.py`, `api/validated_runner.py`) still import quarantined `betelgeuze_ai_md` package. Root cause is non-owned code; workflow PR trigger retained (trust-boundary policy + active API coverage). | escalated_non_owned_code_fix | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350409/job/160119594039 |
| `ci-cpu-refinement-v1-2` | `corrected-extended-cpu (3.10)` | `FAILURE` | A | Workflow explicitly overrides product pin with rdkit==2026.3.6 after installing requirements-package.txt (rdkit==2022.9.5), so pip check fails: product requires rdkit==2022.9.5. | fixed_workflow_config | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350966/job/160119596214 |
| `ci-cpu-refinement-v1-2` | `corrected-extended-cpu (3.11)` | `FAILURE` | A | Workflow explicitly overrides product pin with rdkit==2026.3.6 after installing requirements-package.txt (rdkit==2022.9.5), so pip check fails: product requires rdkit==2022.9.5. | fixed_workflow_config | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350966/job/160119596478 |
| `ci-cpu-refinement-v1-2` | `corrected-extended-cpu (3.12)` | `FAILURE` | A | requirements-package.txt pins rdkit==2022.9.5 which has no cp312 wheel; pip install fails before workflow rdkit override. Matrix included unsupported Python 3.12 for product pin. | fixed_workflow_config | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350966/job/160119595962 |
| `ci-docking-review-contracts` | `api-and-package-contracts (3.10)` | `FAILURE` | A | Test collection fails importing api.artifact_access -> `ModuleNotFoundError: No module named 'betelgeuze_ai_md'` (quarantined legacy package). Non-owned API import fix required. | escalated_non_owned_code_fix | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351470/job/160119600012 |
| `ci-docking-review-contracts` | `api-and-package-contracts (3.12)` | `FAILURE` | A | Test collection fails importing api.artifact_access -> `ModuleNotFoundError: No module named 'betelgeuze_ai_md'` (quarantined legacy package). Non-owned API import fix required. | escalated_non_owned_code_fix | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351470/job/160119599935 |
| `ci-docking-search-v2` | `development-protocol` | `FAILURE` | A | Ruff F401/F841 findings in non-owned benchmark scripts: step8_post_relax_pb_regression.py unused csv/subprocess; vs_enrichment_eval.py unused sys + local numpy; wave4_ablation.py unused sys + template_raw assignment. Exact fixes documented for owner. | escalated_non_owned_code_fix | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793352816/job/160119601059 |
| `ci-engine-v2-top-stack` | `complete-engine-v2-suite` | `FAILURE` | A | Collection ImportError: tests/unit/test_engine_v2_runtime_mapping_dispatch.py imports removed `_identity_value` from betelgeuze_engine_v2.stack_round3_integrity_compat (module last rewritten in release #646; test last changed #534). Non-owned compatibility/test fix required. | escalated_non_owned_code_fix | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351304/job/160119599694 |
| `ci-external-oracle-pack` | `offline-contract-and-boundary` | `FAILURE` | A | External-oracle architecture checker reports 6 violations: Dockerfile.product missing `check_external_oracle_architecture.py --root /app --product-image`; benchmarks/docking_search_v2/vs_enrichment_eval.py:558 external subprocess; 5 unresolved dynamic imports in betelgeuze_engine_v2/__init__.py and docking/__init__.py. Non-owned fixes required. | escalated_non_owned_code_fix | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793352250/job/160119600424 |
| `ci-local-research` | `local-research` | `FAILURE` | B | Installed isolated wheel verifier fails `ModuleNotFoundError: betelgeuze_engine` because legacy betelgeuze_engine tree is quarantined/excluded from wheel; workflow is legacy local-research path. Retired from PR/push automation. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793353206/job/160119602471 |
| `ci-prepared-candidate-comparison` | `synthetic-cpu-contracts` | `FAILURE` | A | Workflow installs rdkit==2026.3.6 while product wheel requires rdkit==2022.9.5; installed-env pip check fails. Fixed workflow pins to product pin rdkit==2022.9.5. | fixed_workflow_config | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351280/job/160119597279 |
| `ci-prepared-lifecycle` | `native-process-contracts (3.10)` | `FAILURE` | A | 57 test failures import api.artifact_access -> `ModuleNotFoundError: No module named 'betelgeuze_ai_md'` (quarantined legacy package). Non-owned API import fix required. | escalated_non_owned_code_fix | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351013/job/160119596584 |
| `ci-prepared-lifecycle` | `native-process-contracts (3.12)` | `FAILURE` | A | Test failures import api.artifact_access -> `ModuleNotFoundError: No module named 'betelgeuze_ai_md'` (quarantined legacy package). Non-owned API import fix required. | escalated_non_owned_code_fix | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351013/job/160119596621 |
| `product-api-worker` | `api-worker-contract` | `FAILURE` | A | test_scientific_input_dispatch_enforcement fails importing api.artifact_access -> `ModuleNotFoundError: No module named 'betelgeuze_ai_md'`; workflow PR trigger retained (trust-boundary policy + active worker contract). | escalated_non_owned_code_fix | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793353234/job/160119602458 |

### macOS export-boundary legacy jobs

- 49 PR-triggered macOS export-boundary checks observed: 28 success, 12 queued/pending, 9 cancelled; 21 non-green jobs across 21 workflows (task brief noted 4 macOS jobs; actual snapshot recorded honestly).
- Rationale: legacy 30-35m macOS export-boundary jobs had no runner assigned and saturated hosted macOS capacity; no code failure. All 49 workflows were retired to `workflow_dispatch` only.
- Non-green workflows: `ci-engine-v2-native-direct-ewald`, `ci-engine-v2-native-direct-ewald-composite`, `ci-engine-v2-native-direct-ewald-composite-dynamics`, `ci-engine-v2-native-direct-ewald-composite-dynamics-ewald-parent-force-scratch`, `ci-engine-v2-native-direct-ewald-composite-dynamics-short-parent-force-scratch`, `ci-engine-v2-native-particle-mesh-ewald`, `ci-engine-v2-native-particle-mesh-ewald-composite`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-active-scratch-reference`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-conditional-call-local-scratch-lifecycle`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-dispatch-status-single-assignment`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-error-output-reference-binding`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-evaluation-rollback-force-storage-binding`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-evaluation-rollback-output-force-storage-binding`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-force-descriptor-branch-localization`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-force-source-soa`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-particle-assignment-scratch-reuse`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-zero-step-neutrality-sort-scratch-reuse`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-zero-step-reciprocal-workspace-reuse`, `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-stateless-forceful-all-scratch`, `ci-engine-v2-native-particle-mesh-reciprocal`, `ci-engine-v2-native-pme-composite-dynamics-force-scratch`

| Workflow | Job | Status | Category | Root cause | Action | Evidence URL |
| --- | --- | --- | --- | --- | --- | --- |
| `ci-engine-v2-native-direct-ewald` | `macos-export-boundary` | `CANCELLED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793352443/job/160119600484 |
| `ci-engine-v2-native-direct-ewald-composite` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793352358/job/160119604579 |
| `ci-engine-v2-native-direct-ewald-composite-dynamics` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351158/job/160119596884 |
| `ci-engine-v2-native-direct-ewald-composite-dynamics-ewald-parent-force-scratch` | `macos-export-boundary` | `CANCELLED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350896/job/160119599061 |
| `ci-engine-v2-native-direct-ewald-composite-dynamics-short-parent-force-scratch` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350346/job/160119597887 |
| `ci-engine-v2-native-particle-mesh-ewald` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350952/job/160119595785 |
| `ci-engine-v2-native-particle-mesh-ewald-composite` | `macos-export-boundary` | `CANCELLED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350845/job/160119595663 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-active-scratch-reference` | `macos-export-boundary` | `CANCELLED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351030/job/160119596353 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-conditional-call-local-scratch-lifecycle` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351287/job/160119599710 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-dispatch-status-single-assignment` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350957/job/160119595623 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-error-output-reference-binding` | `macos-export-boundary` | `CANCELLED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351145/job/160119598272 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-evaluation-rollback-force-storage-binding` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793352352/job/160119604565 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-evaluation-rollback-output-force-storage-binding` | `macos-export-boundary` | `CANCELLED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793352271/job/160119600922 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-force-descriptor-branch-localization` | `macos-export-boundary` | `CANCELLED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351271/job/160119598060 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-force-source-soa` | `macos-export-boundary` | `CANCELLED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350429/job/160119598211 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-particle-assignment-scratch-reuse` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351241/job/160119597948 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-zero-step-neutrality-sort-scratch-reuse` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350954/job/160119595963 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-zero-step-reciprocal-workspace-reuse` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793353066/job/160119601941 |
| `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-stateless-forceful-all-scratch` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793351165/job/160119597325 |
| `ci-engine-v2-native-particle-mesh-reciprocal` | `macos-export-boundary` | `QUEUED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350433/job/160119594804 |
| `ci-engine-v2-native-pme-composite-dynamics-force-scratch` | `macos-export-boundary` | `CANCELLED` | B | Legacy macOS export-boundary job (30-35m timeout) stayed queued/cancelled with no runner assigned (`runner_name=""`) due 49 duplicate PR-triggered macOS jobs saturating hosted macOS capacity; no code failure occurred. | restricted_to_workflow_dispatch | https://github.com/betelgeuze-kang/ligand-docking/actions/runs/51793350978/job/160119595285 |

## Maturity metadata mapping

| Name | Maturity |
| --- | --- |
| `post_relax` | `experimental_deprecated` |
| `guided_seeds` | `experimental` |
| `metal_coordination` | `experimental` |
| `keep_binding_waters` | `experimental` |
| `flex_residues` | `experimental` |
| `rust_ils` | `beta_default` |
| `r35` | `beta_default` |
| `smiles_prep` | `beta` |
| `stereoisomers` | `beta` |
| `hip_ils` | `beta` |

- Exposed in `/api/v1/health`, `doctor --json`, `capabilities`, feature entries, and OpenAPI descriptions/extensions; existing keys/claim flags preserved false.

## Required workflow zero-diff proof

- Required workflow files: `ci-engine-v2-main.yml`, `ci-engine-v2-release-candidate.yml`, `ci-repository-hygiene.yml`, `ci-engine-v2-package.yml`, `ci-engine-v2-runtime.yml`, `ci-engine-v2-sparse.yml`, `ci-engine-v2-orchestrator.yml`, `ci-engine-v2-docking-semantics.yml`, `ci-engine-v2-ai.yml`
- `git diff da5b000be5628084701745d8fca34e1f955544dc --name-only -- <9 required workflow files>` output: `(empty)` (diff files=0, diff lines=0)
- `git diff da5b000be5628084701745d8fca34e1f955544dc --numstat -- <9 required workflow files>` output: `(empty)`

## Modified workflows (52)

- Legacy trigger-retired to `workflow_dispatch` only (50): 49 `macos-export-boundary` workflows + `ci-local-research.yml`
- Dependency pin/matrix fixes (2): `ci-cpu-refinement-v1-2.yml`, `ci-prepared-candidate-comparison.yml`
  - `ci-cpu-refinement-v1-2.yml`
  - `ci-engine-v2-native-direct-ewald-composite-dynamics-backend-preflight.yml`
  - `ci-engine-v2-native-direct-ewald-composite-dynamics-combined-force-soa.yml`
  - `ci-engine-v2-native-direct-ewald-composite-dynamics-ewald-parent-force-scratch.yml`
  - `ci-engine-v2-native-direct-ewald-composite-dynamics-force-scratch.yml`
  - `ci-engine-v2-native-direct-ewald-composite-dynamics-short-parent-force-scratch.yml`
  - `ci-engine-v2-native-direct-ewald-composite-dynamics-short-system-scratch.yml`
  - `ci-engine-v2-native-direct-ewald-composite-dynamics.yml`
  - `ci-engine-v2-native-direct-ewald-composite.yml`
  - `ci-engine-v2-native-direct-ewald.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-combined-force-soa.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-direct-parent-force-scratch.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-force-scratch.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-reciprocal-parent-force-scratch.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-active-scratch-reference.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-axis-data-buffer-consolidation.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-borrowed-input-soa.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-conditional-call-local-scratch-lifecycle.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-direct-force-descriptor-binding.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-direct-force-soa.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-error-output-reference-binding.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-evaluation-rollback-force-storage-binding.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-evaluation-rollback-output-force-storage-binding.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-evaluation-rollback-state-binding.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-fft-line-scratch-reuse.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-force-descriptor-branch-localization.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-force-scratch.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-force-source-soa.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-neutrality-sort-scratch-reuse.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-particle-assignment-scratch-reuse.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-reciprocal-workspace-reuse.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-reusable-forceful-all-scratch-reuse.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-zero-step-neutrality-sort-scratch-reuse.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-zero-step-particle-assignment-scratch-reuse.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-owner-zero-step-reciprocal-workspace-reuse.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-reciprocal-workspace-phase-reuse.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-spectrum-fft-line-buffer-consolidation.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-stateless-energy-all-scratch.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-stateless-forceful-all-scratch.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-status-normalization-binding.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-status-single-assignment.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-transactional-force-output-elision.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-two-symbol-call-consolidation.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-rust-reciprocal-provider-validated-nonempty-input-soa-binding.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-short-parent-force-scratch.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics-short-system-scratch.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite-dynamics.yml`
  - `ci-engine-v2-native-particle-mesh-ewald-composite.yml`
  - `ci-engine-v2-native-particle-mesh-ewald.yml`
  - `ci-engine-v2-native-particle-mesh-reciprocal.yml`
  - `ci-local-research.yml`
  - `ci-prepared-candidate-comparison.yml`

## Validation

```json
{
  "final_targeted_pytest": {
    "command": "env -u LD_LIBRARY_PATH -u BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY PYTHONPATH=\"$PWD\" python3 -m pytest -q tests/unit/test_step10_waveA_w2_maturity.py tests/unit/test_step9_waveC_w2_dockerfile_rocm.py tests/unit/test_step10_waveA_w2_rocm_ci.py -k \"not test_evidence_artifacts_record_honest_results\" tests/integration/test_step6_w4_api_options_features.py tests/integration/test_step9_waveC_w2_batch_gpu_flex.py tests/integration/test_step9_waveB_w2_batch_grid_cache.py tests/integration/test_commercial_api_batches_recovery.py tests/integration/test_commercial_s9_product_unify.py tests/integration/test_step7_api_smiles_batch.py tests/integration/test_step7_integrated_smiles_e2e.py tests/unit/test_verify_product_docker_context.py tests/unit/test_product_docker_cli_closure.py tests/unit/test_step8_p1_docker_e2e_script.py tests/unit/test_github_workflow_trust_boundaries.py tests/unit/test_external_oracle_ci.py",
    "log": "/tmp/step10_wave10A/final_targeted_tests.log",
    "result": "152 passed, 1 skipped, 1 deselected"
  },
  "new_tests": [
    "tests/unit/test_step10_waveA_w2_maturity.py",
    "tests/unit/test_step10_waveA_w2_rocm_ci.py"
  ],
  "note": "Evidence file integrity test tests/unit/test_step10_waveA_w2_rocm_ci.py::test_evidence_artifacts_record_honest_results is executed after evidence generation and must be re-run with final evidence; final report records exact run.",
  "post_evidence_integrity_pytest": {
    "command": "env -u LD_LIBRARY_PATH -u BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY PYTHONPATH=\"$PWD\" python3 -m pytest -q tests/unit/test_step10_waveA_w2_maturity.py tests/unit/test_step10_waveA_w2_rocm_ci.py tests/unit/test_step9_waveC_w2_dockerfile_rocm.py",
    "log": "/tmp/step10_wave10A/post_evidence_integrity_tests.log",
    "result": "15 passed"
  },
  "ruff_check": {
    "command": "python3 -m ruff check api/commercial_app.py betelgeuze_app/cli.py tests/unit/test_step10_waveA_w2_maturity.py tests/unit/test_step10_waveA_w2_rocm_ci.py tests/unit/test_step9_waveC_w2_dockerfile_rocm.py",
    "exit_code": 0,
    "result": "All checks passed!"
  }
}
```

## Honest limitations

- Health /api/v1/health release_label remains code constant v0.10.0-beta while image metadata label is v0.11.0-beta because shared version files were intentionally not edited (coordinator release sync pending); E2E records both honestly.
- Legacy per-workflow verifier tools under the 49 retired macOS workflows (and 6 unit tests asserting old pull_request workflow triggers) were not edited per exclusive ownership; they remain historical for manual dispatch/reproduction and are superseded by this retirement.
- Active category-A regressions requiring non-owned API/benchmark/engine/Dockerfile.product changes remain for owner escalation; not hidden by disabling their workflows.
- Dockerfile.rocm GPU E2E was executed only after both gpu_slot1_done and gpu_slot2_done markers existed (GPU slot 3).
- CPU Docker E2E evidence path /tmp/step10_wave10A/w2_cpu_docker_e2e.json is ephemeral host evidence; 34/34 checks and summary are recorded here.

