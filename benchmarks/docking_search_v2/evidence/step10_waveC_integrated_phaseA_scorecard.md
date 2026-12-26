# Step 10 Wave 10C v2 (`v0.13.0-beta`) — Phase A Integrated Gate Scorecard

- **Decision:** `CONDITIONAL_GO / PHASE_A_ONLY` (no Phase B/C entry, no push/PR/tag)
- **Base:** `cb5696f42f94fa0f7bfac2c88fac033a999ac710` (`origin/main`, `v0.12.0-beta`, PR #651)
- **Day-0 contract freeze:** `bb0f04996` (`step10_waveC_checkpoint_v2_contract.{json,md}`)
- **Coordinator integrated commit:** `a8962ca06` (code merges + v0.13.0-beta sync + initial scorecard; this file is updated in the following evidence-record commit)
- **Prohibitions enforced:** no R4.1 training/weight edits, no sealed cohort evaluation
  (`Sealed-R4-Drug`/`Sealed-R5`), no long 5k/10k GPU stress, `VS_STREAM_MAX_LIGANDS=5000`
  unchanged, frozen physics unchanged default-off, all claim flags `False`,
  `rust_engine_v2` + `rescorer_r4_pose_vs.{py,json}` diff 0 vs base, no push/tag/PR.

## Worker provenance (worker evidence bound to exact code commits)

| Worker | Branch | Code commit | Evidence commit | Merge | GPU receipt |
|---|---|---|---|---|---|
| w3-viewer-native | `w3/step10-wave10C-phaseA` | `e9da3e4fb86482c62736f756697aa5e24cfdc332` | `09ca328fe6d19a201347c3b62dc3bba02b61660f` | `643d98693` | slot1 `pass`, 10 tests, evidence sha `01436a36…c575` |
| w1-io-physics | `w1/step10-wave10C-phaseA` | `eed7a283e04fa0e0f19de6365dbed535c9ce8747` | `d394f34893fba0459507da09d5125e2ced38f31c` | `e1438575d` | slot2 `skipped_no_gpu_in_phaseA`, 9 tests |
| w2-api-ops | `w2/step10-wave10C-phaseA` | `527ca9606ad1fc65d700218350e333eefd6e313e` | `9276bf1749…` + record `df0cc30646ce0b23c7fc587f5d7dc15a66110189` | `81032775a` | slot3 `skipped_no_gpu_in_phaseA`, 11 tests |

Environment: Python 3.10.12; installed native `.so` sha `1e9907be…67e`,
HIP provider sha `515d54b0…4c7c1`; RX 6900 XT gfx1030 (actual `warpSize=32`),
ROCm 6.0.2; disk `/` 121→120 GiB free (>=25 GiB).

## Gate Scorecard (strictly PASS / FAIL / BLOCKED / NOT_RUN)

| Gate | Status | Evidence / notes |
|---|---|---|
| **G0** Base/tag/CI/boundaries | **PASS** | `origin/main=cb5696f42`; PR #651 20/20 required green; Day-0 contract frozen |
| **G1** Checkpoint v2 schema/integrity | **PASS** | `betelgeuze.vs_streaming_checkpoint/2.0.0`; 7 mandatory negative tests + legacy/helper/result_sha/nonfinite pass; bounded GPU flock 10 pass (worker) + 1 pass (merged main); merged-main Wave10C tests 27 pass |
| **G2** API 5,000/.raw/recovery R1,R2,R3,R5,R6 | **PASS** | 5001 rejected HTTP 422/0 jobs; 5000 boundary accepted fast (no long GPU); R1/R2/R3/R5/R6 pass; SQLite `integrity_check=ok`, WAL `[0,0,0]`, 0 stale running. **R4 long GPU streaming + 5000/5000x2 stress is NOT_RUN (deferred Phase B)** |
| **G2-R4** Long real-GPU streaming/scale stress | **NOT_RUN** | Deferred to Phase B pending owner approval; 0 long GPU runs |
| **G3** Native regression/ROCm matrix | **PASS** | cargo 37 pass; default-off 0.0; R4 parity `8.88e-16`/`3.55e-15`; metal v2 wall FD `4.75e-10`; actual probe `warpSize=32` + all 6 kernels wavefront 32 (not assumed 64), 40 CUs, 15.98 GiB; `docs/ROCM_SUPPORT_MATRIX.md` |
| **G4** Data qualification/license/leakage | **BLOCKED** | w1 `G4=BLOCKED`: no commercial-clean licensed non-CASF experimental affinity data locally (PDBbind/BindingDB/ChEMBL raw absent); CASF assay unknown 285; LIT binary 2,675,657 unknown; surrogate `-e_v040` fallback prohibited; zero-leakage ID intersections 0; sequence re-audit blocked (no alignment tool) |
| **G5** PR #651 residual CI + runtime impact | **PASS** | Owner-approved Option 1 remediation: (1) restored exact 2 frozen PR484 leaf workflows from `cabe01deb` (47 other retired workflows untouched; 9 required workflows diff 0) -> `test_exact_profile_manifest_and_contracts` PASS (8/8); (2) restored PR #303 eager native preload in `betelgeuze_engine_v2/__init__.py` (Zero-Torch preserved) -> `test_installed_native_preload_oserror_is_fatal_and_not_retried` PASS; (3) `doctor` fails closed (`healthy=False`, rc=1) and `/api/v1/health` returns HTTP `503` (`status=degraded`, `ready=False`, `executor_available=False`) on installed native `OSError`; (4) consolidated Checkpoint v2 core onto `vs_batch_streamer.py` (`test_step10_waveC_g5_readiness_and_preload.py` 5/5 PASS) |
| **G6** Independent generalization | **BLOCKED** (sub: `NOT_RUN`) | No Sealed-R5/untouched locked local cohort; `Sealed-R4-Drug N=120` = `historical_holdout_reassessment` (62/120 p=0.00813 already observed), NOT independent validation |
| **G7** Deploy docs + supply-chain tooling | **PASS** (vuln scan `NOT_RUN`) | `docs/QUICKSTART.md`, `docs/OPERATIONS_RUNBOOK.md`, `docs/ROCM_SUPPORT_MATRIX.md`; `scripts/audit_supply_chain.sh` exit 0 (2.48s) → 5 separated artifacts: SBOM (local 359 dists/image 62), license report, vulnerability scan **NOT_RUN** (offline/no scanner), secrets scan (8,752 tracked text files, no high-confidence findings), provenance (local SHA + image digest); audit image pre-existing v0.12.0-beta |
| **G8** Integrated verification + Phase A stop | **PASS** | merged w3→w1→w2; v0.13.0-beta sync; protected paths diff 0; 9 required workflows diff 0; historical snapshot verified; cargo 37; broad pytest **464 passed, 20 skipped, 0 failed**; bounded GPU merged main 1 pass under flock; ruff 0; hygiene pass; Zero-Torch pass; no push/tag/PR; workers alive |

## PR #651 Baseline CI Failures (2 residual, job `complete-engine-v2-suite` id `160372749072`)

1. `tests/unit/test_engine_v2_native_particle_mesh_ewald_composite_dynamics_rust_reciprocal_provider_validated_nonempty_input_soa_binding_v1.py::test_exact_profile_manifest_and_contracts` — `ValueError: PR 484 predecessor workflow is not the exact frozen-object transform`: Wave10A `db67ff2c9` replaced frozen predecessor workflow (77,431 B/642 lines) with 9,809 B/124-line dispatch stub; base `cb5696f42` still stub. Non-owned workflow/engine verifier owner action.
2. `tests/unit/test_engine_v2_native_preload.py::test_installed_native_preload_oserror_is_fatal_and_not_retried` — `AssertionError: assert 0 != 0`: eager fatal preload (PR #303 `a03ded315`) removed by lazy-init refactor `a4af538be`. Runtime impact independently verified: execution (CLI dock/API job) fails closed on synthetic native OSError, but package import + CLI capabilities succeed without preload, doctor reports `healthy=True` and API `/health` reports `ok` with native flags false/executor_available true — readiness/preload contract needs non-owned engine owner fix.

Wave10B 15 CI actions cleanly separated: 2 active fixes, 9 pure quarantined jobs / 5 workflows (`workflow_dispatch`), 4 hybrid PR-trust jobs / 3 workflows (PR triggers retained, legacy ai_md steps quarantined, active commercial API tests kept). Required 9 workflows / 20 contexts diff 0.

## Residual Risk Register (top)
- RR1 G4 data/license blocked; no R4.1 without separate approval.
- RR2 G6 independent generalization blocked; Sealed-R4-Drug historical reassessment only.
- RR3 G5 residual 2 CI failures + readiness/preload contract gap — **RESOLVED** in Option 1 G5 remediation (awaiting PR CI confirmation).
- RR4 R4 long GPU streaming + 5,000/5,000x2 stress NOT_RUN (Phase B).
- RR5 vulnerability scan NOT_RUN; Docker audit image pre-v0.13; no new Docker E2E in Phase A.
- RR6 actual warpSize 32/64-thread workgroup fallback caveat.
- RR7 sequence-identity re-audit blocked (no alignment tool).
- RR8 frozen physics limitations carry over (unchanged/default-off).
- RR9 external `/tmp/betelgeuze_casf85/manifest.json` missing in env; minimal 1a30 fixture reconstructed from real `/tmp/step10_wave10A` data for parity testing only (not committed); tests requiring other cases skip.
- RR10 only ESR1_ant full uncapped LIT-PCBA from prior Wave10B; 9 others bounded subsets.

## Phase B Go/No-Go
**NO-GO** for R4.1 training/sealed evaluation until (1) a commercial-use-permitted, license-cleared non-CASF experimental affinity dataset with Kd/Ki/conditions provenance is acquired and approved (no surrogate fallback), (2) a truly untouched independent generalization cohort is locked before selection (G4/G6), and (3) the non-owned CI/preload readiness contract is fixed. Conditional bounded infrastructure/scale work requires separate owner approval, including R4 long real-GPU streaming/5,000/5,000x2 stress under flock and fresh v0.13 Docker/supply-chain vulnerability audit.

All claim flags remain `False`; Phase A stops here.
