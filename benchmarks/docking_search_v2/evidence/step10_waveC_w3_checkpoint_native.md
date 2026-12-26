# Step 10 Wave 10C Phase A — Checkpoint v2, R4 Direct Native, ROCm Support Matrix

- **base_sha**: `cb5696f42f94fa0f7bfac2c88fac033a999ac710`; **worker_commit_sha**: `06d6ee4bbd4a444cdd4fe829086d15c4694a28c0` (evidence committed separately).
- claim_safe / calibrated / scientifically_validated / scientific_validity_green / product_qualified: `False / False / False / False / False`.

## Resource budget (recorded before GPU runs)

```json
{
  "schema_id": "betelgeuze.step10_wave10C_budget_estimate/1.0.0",
  "before_run": {
    "cpu_threads_cap": 7,
    "ram_cap_gib": 12.0,
    "vram_cap_gib": 12.8,
    "disk_growth_cap_gib": 3.0,
    "root_free_gib_before": 121,
    "estimated_gpu_batches": 4,
    "estimated_gpu_cases": 4,
    "estimated_cpu_minutes": 3
  },
  "status": "recorded_before_gpu_runs"
}
```
- Root free before/after: 121 GiB / 121 GiB (growth 0 GiB <= 3 GiB). CPU<=7T, RAM<=12 GiB, VRAM<=12.8 GiB.

## Checkpoint v2 (`betelgeuze.vs_streaming_checkpoint/2.0.0`)

- Required header fields/signature verified; error model `CheckpointError` with version/signature/corrupted/duplicate_batch codes; trailing incomplete newline-less fragment only recovers; complete/mid-file malformed lines, result_sha mismatch, missing/non-finite stored coords fail closed.
- Mandatory 7 negative tests + legacy v1 rejection + helpers/top-coords/R4/mismatch/async tests passed; top coords store f32-rounded finite coordinates + b0 score_terms/total_score; optional R4 direct native inference and async auto-disable (<128 disabled) implemented.

## R4 parity (real JSON, 32 realistic rows)

```json
{
  "n_rows": 32,
  "max_abs_delta_pose_score": 8.881784197001252e-16,
  "max_abs_delta_predicted_pKd": 3.552713678800501e-15,
  "max_abs_delta_vs_rank_score": 3.552713678800501e-15,
  "tier_exact": true,
  "warning_exact": true,
  "pass_le_1e6": true
}
```

## Native default-off / metal verification

```json
{
  "default_off": {
    "cases": {
      "1gpk": {
        "score_diff": 0.0,
        "grad_diff": 0.0,
        "ils_f64_f32_diff": 0.0
      },
      "1h23": {
        "score_diff": 0.0,
        "grad_diff": 0.0,
        "ils_f64_f32_diff": 0.0
      },
      "3ag9": {
        "score_diff": 0.0,
        "grad_diff": 0.0,
        "ils_f64_f32_diff": 0.0
      }
    },
    "max_abs": 0.0,
    "baseline": "/tmp/step10_wave10A/w3/default_off/baseline.json",
    "note": "native Rust code identical to base cb5696f42 (git diff empty for rust_engine_v2/src); stored base-v0.11 frozen values used for 1gpk/1h23/3ag9."
  },
  "metal_v2_fd": {
    "max_abs_fd_error": 4.75282035949931e-10,
    "finite_grad": true
  },
  "rust_engine_diff_vs_base": ""
}
```

## Actual ROCm warp/wavefront probe (gfx1030)

- Hardware `hipDeviceProp_t::warpSize=32`; GPU AMD Radeon RX 6900 XT gfx1030, 40 CUs, globalMem 17163091968 bytes (~15.98 GiB), HIP runtime/driver 60032831.
- Compiled kernels all `.wavefront_size=32` (grid_radial, grid_fill, ils_search, ils_search_subwarp, ils_merge, ils_eval_pose); private segment sizes 0/272/2064/0/1040/0. Probe sha256 `ac0fbfcc6efc6c3c40c3b74861e8c6cf106ecc6132abf4b908202f6fe09e797e`.
- Caveat: Wave 9/10 GPU kernels were validated with 64-thread workgroup fallback (two 32-lane waves); do not assume 64 lanes. See `docs/ROCM_SUPPORT_MATRIX.md`.

## Bounded GPU check / tests / artifacts

- Bounded real-GPU check under `flock /tmp/step10_wave10C/gpu.lock`: **10 passed** (small fixture 4 cases/2 batches; no long stress run). Receipt: `/tmp/step10_wave10C/gpu_slot1_receipt.json`.
- Cargo 37 passed/0 failed; w1 Wave10B tests 15 passed; ruff 0 errors; git diff --check clean; hygiene PASS after commit.
- Fresh wheel sha256 `8256df16da1358e88c040f7522429e03f8bc4ac74f67ddc8f64f5703af8a7259`, site `/tmp/step10_wave10C/w3_site`; provider lib sha256 `515d54b0706306b8b901be6f387abc9548ee4cb475b7056d463f77eba2f4c7c1`; ROCm matrix `docs/ROCM_SUPPORT_MATRIX.md` sha256 `193cba91483eee0bd78ade3f8bca639a2134b610d05f8d6b99ea89c1581fe27e`.

## Honest limitations

- Phase A only: no training/R4.1, no sealed cohort evaluation, no 5k/10k long GPU stress, no VS_STREAM_MAX_LIGANDS changes, no frozen physics extensions, no claim promotion.
- R4 real JSON parity uses w1 NumPy reference and real rescorer_r4_pose_vs.json (32 rows: max absolute deltas <= 3.6e-15, exact tier/warning).
- Default-off 1gpk/1h23/3ag9 verified max|delta|=0.0 against stored Wave10A frozen baseline with wheel built from base code; git diff of rust_engine_v2/src vs base cb5696f42 is empty.
- Metal v2 wall finite-difference derivative max abs error 4.75e-10 (read-only verification).
- Actual hardware warpSize and compiled kernel wavefront size are 32 (gfx1030); prior 64-lane workgroup fallback caveat documented in docs/ROCM_SUPPORT_MATRIX.md.
- R4 feature extraction when streamer receives poses without explicit pose_features/vs_features depends on w1 R2 feature extractor and live scorer session; missing features/weights fail closed.
