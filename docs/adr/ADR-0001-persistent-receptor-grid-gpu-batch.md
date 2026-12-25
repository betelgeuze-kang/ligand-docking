# ADR-0001: Persistent Receptor Grid GPU Batch (1,000–10,000 VRAM-Resident Poses)

- **Status:** Superseded by ADR-0002
- **Date:** 2026-12-25
- **Decision scope:** ScorerV2 / 3D affinity-grid batch scoring acceleration on qualified ROCm HIP devices
- **Claim boundary:** Research/geometric diagnostic only; `claim_safe=False`, `calibrated=False`, `scientifically_validated=False`, `scientific_validity_green=False`, `product_qualified=False`

> **Supersession notice (2026-12-25):** This ADR is **Superseded by
> [ADR-0002](ADR-0002-gpu-resident-ils-rocm.md)**. The score-only persistent
> receptor-grid batch design below was not adopted for Step 9 Wave B because
> (1) its measured score-only 10,000-pose batch end-to-end speedup is **0%**
> (the scoring kernel is not the end-to-end bottleneck and transfer/orchestration
> overhead cancels the device-kernel saving), and (2) its requirement that a
> 3D interpolated affinity grid match exact pairwise ScorerV2 to `<= 1e-12` is
> mathematically self-contradictory. ADR-0002 pivots to a GPU-resident ILS
> search design (`hip_grid_build` + `hip_ils_search`) whose parity oracle is the
> Rust `f32` 3D-grid evaluator, with exact `f64` pairwise scoring kept only for
> final polish. See Section 11 for the full rationale. The Phase 1 evidence and
> measurements below remain historical record.

## Executive summary / 요약

**English.** Phase 1 delivered a real ROCm 6.0.2 / gfx1030 `hip_safe` and
`hip_fast` ScorerV2 affinity-grid provider with binary64 parity to Rust CPU
`scorer_v2` within `max |Δ| = 1.776e-15` (`max relative Δ = 2.572e-16`, target
`≤1e-12` / `<= 1e-12`) and clean `RUNPATH` resolution without `LD_LIBRARY_PATH`. However,
the current provider uploads query data and copies results on every call,
uses a naive per-ligand batch kernel, and is **slower than Rust CPU** on the
Phase 1 N=10/50/200 microbenchmark (CPU/HIP median ratios `0.0252`, `0.0581`,
`0.0703`; `hip_fast` 3.77/6.58/17.74 ms vs CPU 0.095/0.382/1.247 ms). This ADR
proposes an opt-in **persistent `HipReceptorGridSession`** that uploads the
receptor arrays and a 3D affinity/surface grid once per receptor, keeps
1,000–10,000 ligand poses resident in VRAM, computes the eight ScorerV2 terms
plus validity/clash diagnostics without per-pose host round-trips, and streams
chunks only when a VRAM budget cap would be exceeded. The scope is strictly
grid-scoring batch acceleration — not docking search, ILS, or conformer
generation. The feature stays default-off, CPU-only environments stay
fail-closed with **no CPU fallback**, the product runtime remains zero-torch,
and no scientific/affinity claim is promoted.

**한국어.** Phase 1은 실제 ROCm 6.0.2 / gfx1030 환경에서 Rust CPU
`scorer_v2`와 `max |Δ| = 1.776e-15` (`max relative Δ = 2.572e-16`, 허용
`<= 1e-12`) 이내로 일치하는 `hip_safe`/`hip_fast` ScorerV2 affinity-grid
provider를 완성했고 `LD_LIBRARY_PATH` 없이 `RUNPATH`로 `libamdhip64.so.6`을
해석한다. 다만 현재 provider는 호출마다 H2D/D2H 복사와 단순 per-ligand
batch 커널을 사용하므로 Phase 1의 N=10/50/200 소규모 벤치마크에서 Rust
CPU보다 느리다(CPU/HIP 중앙값 비율 `0.0252`, `0.0581`, `0.0703`). 본 ADR은
receptor별로 **persistent `HipReceptorGridSession`**을 한 번 생성해 receptor
배열과 3D affinity/surface grid를 한 번만 업로드하고, 1,000–10,000개 pose를
VRAM에 상주시켜 per-pose host 왕복 없이 ScorerV2 8개 항과
validity/clash 진단을 계산하는 opt-in 설계를 제안한다. VRAM 예산을
초과하면 chunk 단위로 스트리밍하며, 범위는 **grid-scoring batch 가속만**으로
한정한다(도킹 탐색/ILS/컨포머 생성은 제외). 기본값은 off, CPU-only 환경은
CPU fallback 없이 fail-closed, product runtime은 zero-torch를 유지하며
어떠한 affinity/scientific claim도 승격하지 않는다.

## 1. Context and problem

### 1.1 Phase 1 state (verified evidence)

The Step 7 / Phase 1 HIP provider (`native/src/hip/provider.h`,
`docking_scorer_v2_affinity.hip`, `scorer_v2_affinity_fast_provider.hip`,
`provider.hip`, `scorer_v2_affinity_stub.cpp`) exposes two C ABI lanes:

- `hip_safe`: deterministic binary64 parity lane with fixed serial
  accumulation order and explicit device synchronization.
- `hip_fast`: multi-ligand batch lane, currently one thread per ligand, up to
  256 ligand queries per call, with the same deterministic per-ligand order.

Phase 1 reference evidence:

- `benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json`
- `native/src/hip/README.md` and `native/src/hip/provider.h`
- `native/src/hip/docking_scorer_v2_affinity.hip`
- `tests/unit/test_step7_hip_rocm.py`
- `betelgeuze_engine_v2/docking/hip_affinity_provider.py`
- `native/CMakeLists.txt` (ROCm `RUNPATH`/build wiring)

Measured on RX 6900 XT (`gfx1030`), ROCm 6.0.2-115, HIP 6.0.32831, matching
device libraries `ocml.bc`/`ockl.bc` (SHA-256
`49bb4f72...ef52982` / `2f04f03d...39466ac57`):

- **Parity:** `hip_safe` and `hip_fast` match Rust CPU `scorer_v2` across all
  eight terms (`gauss1`, `gauss2`, `repulsion`, `hydrophobic`, `hbond`, `elec`,
  `internal`, `box_wall`) with `max abs Δ = 1.7763568394002505e-15` and
  `max rel Δ = 2.5719031740621005e-16` (tolerance `1e-12`), deterministic
  repeated runs exact, and 200-ligand batch parity `<= 1e-12`.
- **Runtime overhead:** every `score_batch` call creates/validates the query
  descriptors, performs H2D copies for receptor + ligand + pair arrays, runs
  the kernel, synchronizes, and performs a D2H copy. The kernel assigns one
  serial thread per ligand; it does not amortize device residency or use a
  fast tiled/parallel pose layout.
- **Phase 1 throughput (synthetic 256-receptor / 12-ligand-heavy fixture,
  `RAYON_NUM_THREADS=4` Rust CPU reference, representative committed report
  run; timings vary slightly run-to-run and exact values are in the report):**

| Batch N | `hip_fast` median ms | Rust CPU 4-thread median ms | `speed_ratio_cpu_over_hip` | `hip_speedup_vs_cpu_if_gt_1` (CPU/HIP) |
|---:|---:|---:|---:|---:|
| 10 | 3.7685 | 0.0951 | 0.02524 | 0.02524 |
| 50 | 6.5790 | 0.3820 | 0.05806 | 0.05806 |
| 200 | 17.7380 | 1.2468 | 0.07029 | 0.07029 |

The historical field `hip_speedup_vs_cpu_if_gt_1` is defined as the honest
**CPU-over-HIP** ratio (`cpu_median / hip_median`), identical to
`speed_ratio_cpu_over_hip`; values `< 1` mean HIP is slower. Phase 1 makes no
speedup claim.

### 1.2 Problem statement

For virtual screening or pose rescoring batches of 1,000–10,000 poses against
one fixed receptor, per-call receptor upload, descriptor staging, per-ligand
host round-trips, and launch/sync latency dominate. The Phase 1 batch lane
therefore cannot demonstrate GPU benefit even though its numerical parity is
established. Phase 2 must:

1. Upload receptor arrays and/or a 3D affinity/surface grid once per receptor.
2. Keep pose inputs and outputs resident in VRAM for batches of 1,000–10,000
   poses (or stream deterministic chunks when a budget cap is exceeded).
3. Compute ScorerV2's eight terms plus validity/clash diagnostics on-device
   without per-pose host synchronization or per-pose D2H copies.
4. Preserve Phase 1 deterministic parity and fail-closed security boundaries.

## 2. Scope and non-goals

### In scope

- Persistent receptor/grid upload and session lifecycle for ScorerV2
  affinity-grid batch scoring (`scorer_v2`, 8 terms, grid/box terms).
- GPU-resident pose batches of 1,000–10,000 poses with device buffers, pinned
  host staging, streams, chunking, and bounded VRAM budgets.
- On-device output of only scores, score terms, validity/clash diagnostics,
  and top-k indices/scores.
- C ABI design, Python provider session API, feature/doctor reporting,
  benchmark harness, parity/determinism tests, and build/RPATH handling.
- Opt-in rollout and fail-closed behavior on unavailable/unsupported systems.

### Explicit non-goals / scope boundaries

- **Not** docking search, ILS/torsion refinement, conformer generation, pose
  clustering, or neural rescoring (`R2`/`R3.5`) in this phase. Those remain
  on their existing CPU/Rust paths until separately designed and qualified.
- **Opt-in and default off.** No default pipeline path may enable it without
  an explicit option and feature-availability check.
- **CPU-only remains fail-closed.** If the HIP provider/session is unavailable
  or a device/library error occurs, calls fail with a typed error; there is
  **no CPU fallback** in the native ABI or Python provider.
- **Zero-torch product runtime.** The session wrapper, feature probes, and
  tests must never import `torch`.
- **No claim promotion.** All outputs remain geometric/research diagnostics:
  `claim_safe=False`, `calibrated=False`, `scientifically_validated=False`,
  `scientific_validity_green=False`, `product_qualified=False`. No binding
  affinity or docking-accuracy claim is made. Existing sealed benchmark
  tables/numbers are untouched.

## 3. Proposed architecture and ABI

### 3.1 Components

1. **Persistent receptor/grid session (`HipReceptorGridSession`).**
   Created once per `(receptor, grid/scorer params, device, lane)` tuple.
   Uploads receptor SoA arrays and builds/uploads the 3D affinity/surface grid
   (or equivalent device-resident receptor spatial structure) once. The
   session holds device buffers, stream handles, pinned host staging ring,
   cached device properties, and deterministic execution metadata.
2. **Pose batch buffer (1,000–10,000 poses).** SoA device buffers for pose
   coordinates, per-atom radius/vdW/charge/flags, topology pairs, and output
   rows. A shared-topology fast path uploads ligand topology once and stores
   only per-pose coordinates; the general path supports heterogeneous ligand
   topologies via per-pose offsets.
3. **Batch kernel(s).**
   - Receptor/grid preparation kernel(s) run at session creation (or explicit
     grid rebuild), not per pose batch.
   - Score kernel computes the canonical eight ScorerV2 terms for each pose.
     It assigns one work-group/lane per pose (or tiles poses) with fixed
     per-pose accumulation order, reads receptor/grid from device memory, and
     writes score/terms/validity rows directly to device output buffers.
   - Validity/clash diagnostic kernel computes pose validity flags, clash
     counts/min distances, and box/steric diagnostics directly on device.
     Diagnostics are bounded and deterministic; they do not mutate ranking
     unless a future caller opts into a documented policy.
   - Top-k kernel selects bounded top-k rows by `(score, stable_id)` on device
     and returns only the requested k; no full-row D2H is required unless the
     caller asks for all rows.
4. **Streaming/chunking and host staging.** Inputs may be staged through a
   bounded pinned host ring (`hipHostMalloc` / `hipHostRegister` where
   available) and copied with one or two HIP streams per session. When the
   requested batch fits the VRAM cap, all 1k–10k poses remain device-resident
   for repeated scoring calls. When it exceeds the cap (or a single allocation
   fails), the driver computes a deterministic chunk size and streams chunks
   through a bounded device buffer, preserving canonical input order and
   returning only the output rows/top-k.
5. **No per-pose host round-trips.** A normal `score_poses` call performs at
   most one host-to-device input transfer (or chunked transfers) and one
   device-to-host output transfer per chunk; there is no host readback inside
   the pose loop and no per-pose synchronization.

### 3.2 C ABI sketch (versioned, C-compatible)

Names are proposed and stay separate from the existing ScorerV2 v1 batch ABI;
the closed-source public engine version script/export map is not widened
without a separate ABI qualification.

```c
#define BG_HIP_RECEPTOR_GRID_SESSION_ABI_VERSION 1u
#define BG_HIP_RECEPTOR_GRID_SCHEMA_ID "betelgeuze.engine_v2.hip_receptor_grid_session/1.0.0"
#define BG_HIP_RECEPTOR_GRID_MAX_POSES_PER_BATCH 10000u
#define BG_HIP_RECEPTOR_GRID_MIN_RESIDENT_POSES 1000u
#define BG_HIP_RECEPTOR_GRID_MAX_RECEPTOR_ATOMS 4096u
#define BG_HIP_RECEPTOR_GRID_MAX_LIGAND_ATOMS 512u
#define BG_HIP_RECEPTOR_GRID_MAX_PAIRS 4096u
#define BG_HIP_RECEPTOR_GRID_MAX_GRID_VOXELS 8u * 1024u * 1024u
#define BG_HIP_RECEPTOR_GRID_ALIGNMENT 64u

typedef struct bg_hip_receptor_grid_session_v1
    bg_hip_receptor_grid_session_v1; /* opaque handle */

typedef struct bg_hip_receptor_grid_descriptor_v1 {
    uint32_t struct_size;
    uint32_t abi_version;
    int32_t device_ordinal;
    uint32_t lane; /* 0 = hip_safe binary64 parity, 1 = hip_fast deterministic */
    size_t receptor_atom_count;
    const double *receptor_x, *receptor_y, *receptor_z;
    const double *receptor_radius, *receptor_vdw, *receptor_charge;
    const uint8_t *receptor_hydrophobic, *receptor_donor,
                  *receptor_acceptor, *receptor_metal;
    double box_center[3], box_half[3];
    double grid_spacing, grid_margin;
    uint32_t grid_dims[3];      /* Nx, Ny, Nz; validated against voxel cap */
    uint32_t grid_channels;     /* 8 = affinity/surface channels */
    double r_on, r_cut, w_g1, w_g2, w_rep, w_hyd, w_hb, w_elec;
    double w_box, w_core, core_vdw_ratio, soft_rep_scale;
    const uint8_t *precomputed_grid; /* optional host grid; else built on device */
    size_t precomputed_grid_bytes;
    uint64_t lru_cache_key_lo, lru_cache_key_hi; /* SHA-256 key supplied by host */
    uint64_t reserved[8];
} bg_hip_receptor_grid_descriptor_v1;

typedef struct bg_hip_pose_batch_descriptor_v1 {
    uint32_t struct_size;
    uint32_t abi_version;
    size_t pose_count;             /* [1, 10000], or 0 for resident-only reset */
    size_t ligand_atom_count;      /* shared-topology path; 0 if heterogeneous */
    const uint64_t *pose_offsets;  /* [pose_count+1] heterogeneous offsets */
    const double *positions;       /* SoA: x/y/z arrays or [3][total_atoms] */
    const double *positions_y, *positions_z;
    const double *radius, *vdw, *charge;
    const uint8_t *hydrophobic, *donor, *acceptor;
    size_t internal_pair_count;
    const uint32_t *internal_pair_i, *internal_pair_j;
    size_t internal_rep_only_pair_count;
    const uint32_t *internal_rep_only_pair_i, *internal_rep_only_pair_j;
    const double *internal_rep_only_pair_r_core;
    uint32_t flags;                /* bit 0: keep batch resident; bit 1: return all rows */
    uint64_t reserved[8];
} bg_hip_pose_batch_descriptor_v1;

typedef struct bg_hip_receptor_grid_output_v1 {
    uint32_t struct_size;
    uint32_t abi_version;
    size_t capacity;               /* max rows accepted in output arrays */
    size_t evaluated_count;
    double *total_score;           /* [evaluated_count] */
    double *score_terms;           /* [evaluated_count * 8], canonical order */
    double *grid_interaction_energy;
    double *grid_box_energy;
    uint8_t *validity_flags;       /* typed validity bitset/bytes */
    uint32_t *clash_count;
    double *min_clash_distance;
    uint32_t *top_k_indices;       /* [top_k] when requested */
    double *top_k_scores;
    uint64_t *reserved_rows;       /* zeroed on success */
    uint64_t reserved[8];
} bg_hip_receptor_grid_output_v1;
```

Proposed exported functions (using the standalone provider shared-library
boundary; engine export map remains frozen unless separately approved):

```c
uint32_t bg_hip_receptor_grid_session_abi_version_v1(void);

int32_t bg_hip_receptor_grid_session_create_v1(
    const bg_hip_receptor_grid_descriptor_v1 *descriptor,
    bg_hip_receptor_grid_session_v1 **out_session,
    char *error_message, size_t error_capacity);

void bg_hip_receptor_grid_session_destroy_v1(
    bg_hip_receptor_grid_session_v1 *session);

int32_t bg_hip_receptor_grid_session_info_v1(
    const bg_hip_receptor_grid_session_v1 *session,
    size_t *receptor_atom_count, size_t *grid_bytes,
    size_t *resident_pose_capacity, char *error_message,
    size_t error_capacity);

int32_t bg_hip_receptor_grid_upload_poses_v1(
    bg_hip_receptor_grid_session_v1 *session,
    const bg_hip_pose_batch_descriptor_v1 *poses,
    char *error_message, size_t error_capacity);

int32_t bg_hip_receptor_grid_score_poses_v1(
    bg_hip_receptor_grid_session_v1 *session,
    const bg_hip_pose_batch_descriptor_v1 *poses,
    size_t top_k,
    bg_hip_receptor_grid_output_v1 *output,
    char *error_message, size_t error_capacity);

int32_t bg_hip_receptor_grid_invalidate_v1(
    bg_hip_receptor_grid_session_v1 *session);
```

Lifecycle: `create` validates descriptors/ranges, creates/retains the selected
device context, uploads receptor arrays/grid, allocates output/workspace, and
returns a typed failure on any missing library/device/OOM condition.
`upload_poses` optionally stages a resident batch; `score_poses` may accept
resident poses or an inline descriptor. `destroy` is idempotent for non-NULL
handles and frees all device/pinned memory/streams. A session may be reset via
`invalidate`; no global implicit state is used.

Error codes (names symbolic; mapping to existing `BG_STATUS_*` in provider.h):

- `BG_HIP_GRID_OK (0)`
- `BG_HIP_GRID_INVALID_ARGUMENT` — malformed descriptor, bounds, nonfinite
  data, unsupported alignment/layout, reserved fields non-zero.
- `BG_HIP_GRID_BACKEND_UNAVAILABLE` — stub/CPU-only build, no qualified
  ROCm/GPU, or exported symbol missing; fail-closed, never CPU fallback.
- `BG_HIP_GRID_DEVICE_UNAVAILABLE` — requested ordinal invalid/invisible.
- `BG_HIP_GRID_CAPACITY_OVERFLOW` — receptor/pose/grid/pair/output limits or
  VRAM/session budget exceeded even after chunk planning.
- `BG_HIP_GRID_OOM` — HIP allocation/pinned allocation failure; no CPU
  fallback.
- `BG_HIP_GRID_ABI_MISMATCH` — `abi_version`/`struct_size` mismatch.
- `BG_HIP_GRID_NONFINITE` — score/term/grid result nonfinite.
- `BG_HIP_GRID_LAUNCH_FAILED` / `BG_HIP_GRID_SYNC_FAILED` — execution errors.
- `BG_HIP_GRID_CACHE_MISMATCH` — supplied cache key/descriptor tuple mismatch.

Limits: receptor atoms `<= 4096`, ligand atoms/pose `<= 512`, internal pair
counts `<= 4096` each (matching Phase 1), poses per call `<= 10000`, grid
voxels `<= 8M` per channel layout, output capacity bounded by caller. Every
count/size uses checked arithmetic; input pointers are validated before any
device copy.

### 3.3 Numerics, lanes, and determinism

- `hip_safe` is the authoritative parity lane: binary64 arithmetic, no
  fast-math/contraction, fixed canonical order
  (receptor loop/ligand loop/pair/box order matching Phase 1), explicit
  synchronization, repeated runs bit-identical, parity to Rust CPU
  `scorer_v2` `<= 1e-12` on all eight terms.
- `hip_fast` preserves deterministic semantics: parallel across poses/work-
  groups and optional shared receptor/grid residency, but each pose's term
  accumulation follows the same canonical order (no floating-point atomics,
  no nondeterministic reductions). Fast lane parity acceptance target remains
  `<= 1e-12` against CPU/`hip_safe` for the documented fixtures; lower-precision
  or reduced-order expansion would require a separate versioned lane/schema
  and cannot alter `hip_safe` parity.
- Outputs only contain scores/terms/validity/top-k; diagnostics never
  reorder or mutate caller data implicitly.
- Deterministic tie-break for top-k: `(score, stable_pose_index)` ascending.

### 3.4 Memory layout and alignment

- Structures are versioned with `struct_size`/`abi_version` + reserved zero
  fields; arrays are structure-of-arrays (SoA), 64-byte aligned base pointers,
  and 8-byte element alignment (`double`) / 4-byte (`uint32_t`) / 1-byte
  flags. Row output stride aligns to 64 bytes.
- Receptor device buffers: `x/y/z/radius/vdw/charge` f64 arrays (~6×8 bytes/
  atom) plus four `uint8_t` flag arrays.
- Grid layout: `[channel][z][y][x]` binary64 (or explicitly versioned f64
  parity layout), with `grid_dims`/channels in descriptor and voxel count
  validated before allocation.
- Pose buffers: concatenated per-pose atom arrays with `pose_offsets`
  (shared-topology fast path stores one topology and pose coordinates only);
  pairs flattened with per-pose offsets; max pair limits enforced. Output
  arrays are contiguous per requested field (or one aligned row structure).
- Pinned host staging: bounded ring allocated with `hipHostMalloc` (or
  fallback pageable staging only when documented), sized by chunk policy;
  pinned cap default 512 MiB, adaptive chunk size reduces chunk poses if
  needed. Pinned memory is host RAM, not counted as VRAM, but is budgeted
  separately and freed on session destruction.

### 3.5 Caching, lifecycle, and thread/context safety

- Cache key: SHA-256 over canonical receptor coordinates/types/charges/flags,
  box/layout, grid spacing/margin/dims/channels, scorer config fields, device
  ordinal/architecture, ROCm/driver version, ABI/schema version, and lane.
  Host supplies `lru_cache_key_lo/hi` or the provider computes the canonical
  hash; mismatch fails closed (`CACHE_MISMATCH`).
- Session is bound to one device ordinal/context; creation and destruction
  must occur on a thread that owns/serializes the device context, or the
  wrapper must document/implement context ownership. One in-flight
  `score_poses` per session is protected by a host mutex; calls on the same
  session serialize. Multiple sessions on one device are allowed subject to
  VRAM budget; concurrent streams within one session are future work.
- Handles must not be shared across processes/forks; no destructor runs in a
  forked child. Host memory and device buffers are explicitly freed; no
  unowned global cache holds device memory across callers.
- At most an explicit bounded LRU of sessions (if enabled) may exist; eviction
  is deterministic and destroys device resources; default no cross-request
  hidden cache.

## 4. VRAM budget on RX 6900 XT (16GB / 16 GB class device)

On the 16GB RX 6900 XT, the measured Phase 1 baseline (host-wide `rocm-smi --showmeminfo vram`, shared
GPU): total `17,163,091,968` bytes (~16 GiB reported), used before HIP
workload `1,068,683,264` bytes (~1.07 GB), final used `1,274,077,184` bytes;
delta `205,393,920` bytes (~195.9 MiB) for first provider/context work.
Reserve at least **2 GiB** free for driver/other processes/fragmentation and
cap session allocations at `min(0.75 * free, 12 GiB)` unless an explicit
override is supplied; allocations failing the cap are rejected or streamed.

Budget formulas (P = poses, L = ligand heavy atoms per pose, pair counts
`I`/`R`, grid voxels `V = Nx*Ny*Nz`, channels `C`):

- Receptor arrays: `R_bytes = 8*(6*R_atoms) + 4*R_atoms` (max 4096 atoms =
  `212,992 B` ≈ 208 KiB).
- 3D grid (baseline `128^3` voxels × 8 f64 channels): `G_bytes = V*C*8 =
  134,217,728 B` (128 MiB). Compact `64^3` grid = 16 MiB; 16-channel
  f64 variant = 256 MiB.
- Per-pose input/output typical (L=32, I=16, R=16): per atom `24 pos + 8
  radius + 8 vdw + 8 charge + 4 flags = 52 B` → `1,664 B`; internal pairs
  `16*8 = 128 B`; rep-only pairs `16*16 = 256 B`; output row (total, 8 terms,
  grid energies, validity flags/clash fields) `128 B` → **`2,176 B/pose`**.
- Per-pose dense worst-case (L=512, I=4096, R=4096): `512*52 = 26,624 B` +
  `4096*8 = 32,768 B` + `4096*16 = 65,536 B` + `128 B` output =
  **`125,056 B/pose`**.
- Profile scratch/workspace: reserve `64 MiB` fixed for block reductions,
  diagnostics, and top-k; context overhead measured ~196 MiB delta; reserve
  additional 256 MiB safety within session cap.

| Component | 1,000 poses | 5,000 poses | 10,000 poses |
|---|---:|---:|---:|
| Receptor + baseline 128³×8 f64 grid (`134,430,720 B`) | 128.2 MiB | 128.2 MiB | 128.2 MiB |
| Pose buffers — typical (L=32, 16/16 pairs, 2,176 B/pose) | 2.08 MiB | 10.38 MiB | 20.75 MiB |
| Pose buffers — dense worst-case (L=512, 4096/4096, 125,056 B/pose) | 119.26 MiB | 596.31 MiB | 1,192.63 MiB |
| Total including receptor+grid — typical | **130.3 MiB** | **138.6 MiB** | **149.0 MiB** |
| Total including receptor+grid — dense worst-case | **247.5 MiB** | **724.5 MiB** | **1,320.8 MiB** |

Even the conservative dense 10,000-pose footprint (~1.29 GiB) plus 64 MiB
scratch plus ~196 MiB context is below a 2 GiB working set and far below the
12 GiB session cap. If a future receptor/grid/channel or pose topology pushes
the requested batch beyond the session cap (or `hipMalloc` fails), the provider
must compute a deterministic chunk size (smallest of requested batch and
`floor(cap / bytes_per_pose)`, at least 256 poses) and stream chunks through a
bounded device buffer; if even one chunk cannot fit or validate, return
`CAPACITY_OVERFLOW`/`OOM` fail-closed, never CPU fallback. Pinned staging ring
is capped at 512 MiB host RAM (double-buffered; dense chunk ~2,048 poses fits
within ~488.5 MiB, adaptive reduction otherwise); pinned allocation failure
may fall back to pageable staging or fail closed with typed error, never to
CPU scoring.

## 5. Integration plan

### 5.1 Python provider, feature flags, doctor

- Extend `betelgeuze_engine_v2.docking.hip_affinity_provider` with an opt-in
  `HipReceptorGridSession` wrapper (ctypes, explicit library path discovery
  only via `BETELGEUZE_HIP_PROVIDER_LIBRARY`; no implicit `/tmp` guess):
  `create(receptor, config, lane="hip_safe"|"hip_fast", device_ordinal=0,
  grid=..., cache_key=...)`, `upload_poses(...)`, `score_poses(poses,
  top_k=...)`, `invalidate()`, `close()`, context-manager support, and
  `info()`. Existing `HipScorerV2AffinityGridBatchProvider` API/ABI stays
  unchanged for compatibility; new session symbols live in the standalone
  provider library and are probed separately.
- Availability probe returns structured fields (e.g.
  `features.hip_batch.receptor_grid_session_available`,
  `hip_safe_session_available`, `hip_fast_session_available`,
  `session_abi_version`, `max_resident_poses=10000`) alongside existing
  `hip_batch` fail-closed status. CPU-only/default environments report
  unavailable/fail-closed stub (`fallback_to_cpu=False`).
- `doctor --json` exposes these fields; product runtime remains zero-torch.
  User-facing API option scope (documented now, implemented behind opt-in
  flag in Phase 2): `hip_grid_session=false` default, explicit option only
  for score-only batch endpoints; rejected with HTTP 400/fail-closed when
  unavailable; never enabled implicitly for standard docking jobs.

### 5.2 Benchmark, parity, determinism, and build

- Extend the HIP benchmark harness (`tests/unit/test_step7_hip_rocm.py` and
  report `benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json`
  or a Phase 2 evidence file) with N=1,000 / 5,000 / 10,000 tests comparing
  `HipReceptorGridSession` (both lanes) against current per-call `hip_fast`
  and Rust CPU 4-thread (`RAYON_NUM_THREADS=4`). Maintain arithmetic
  invariants: `hip_speedup_vs_cpu_if_gt_1 == speed_ratio_cpu_over_hip ==
  cpu_median/hip_median`, ligands/sec formulas, score diff `<= 1e-12`,
  success statuses, and no false speedup (`>1` only if genuinely measured).
- Parity tests cover all eight terms across Phase 1 fixtures + N=1k/5k/10k
  resident/chunked batches, deterministic repeat runs, top-k tie stability,
  chunk-vs-unchunked equality, failure paths (invalid input, unavailable
  device, OOM/cap), and CPU-only fail-closed with zero torch. Existing
  `tests/unit/test_step6_w4_hip_provider.py` and API tests must remain
  passing.
- Build/RPATH: `native/CMakeLists.txt` sets explicit ROCm `BUILD_RPATH`/
  `INSTALL_RPATH` for `betelgeuze_engine` (`BUILD_WITH_INSTALL_RPATH` avoids
  CMake 3.22 empty RUNPATH components) and the standalone provider custom
  link has explicit `-Wl,-rpath,${BG_HIP_ROCM_ROOT}/lib`. Both
  `libbetelgeuze_engine.so` and `libbetelgeuze_hip_provider.so` must resolve
  `libamdhip64.so.6` under `env -u LD_LIBRARY_PATH` via `readelf -d`/`ldd`.
  Test discovery uses only explicit `BETELGEUZE_HIP_PROVIDER_LIBRARY` or a
  report CLI `--library` path; clean no-env runs skip real-device tests with
  clear reasons and zero failures.

### 5.3 Rollout, migration, and rollback

- **Phase 2a (ABI/stub):** add header/structs/functions and fail-closed stub
  exports; Python wrapper/doctor probes; no default change.
- **Phase 2b (device session core):** receptor upload + grid/session + pose
  batch scoring/validity/top-k; binary64 `hip_safe` parity tests.
- **Phase 2c (streaming/memory):** pinned staging/streams, chunk planner,
  VRAM budget guards/OOM paths, 1k/5k/10k benchmark harness/report.
- **Phase 2d (integration/rollout):** opt-in API option/docs, doctor fields,
  feature flag tests, performance qualification; explicit opt-in only.
- **Migration:** existing per-call provider remains supported as fallback
  *implementation choice for callers*, not automatic CPU fallback; no existing
  ABI/table/report is mutated. Rollback = disable feature flag and keep
  Phase 1 per-call/CPU paths; no persisted state migration.

## 6. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| VRAM fragmentation / multi-process contention | OOM despite nominal size | budget cap, chunk planner, free before allocate, reserve 2 GiB, fail closed with typed OOM, no CPU fallback |
| ROCm 6.0.2 / gfx1030 driver or runtime differences | wrong availability/UB | explicit qualified ROCm 6.0.2 / gfx1030 gating, clean-env RPATH tests, hardware capability probe, ABI/version checks |
| Numerical order / non-determinism | parity or repeat-run drift | `hip_safe` canonical serial binary64 accumulation; no fast-math/atomics; `hip_fast` per-pose deterministic order; repeated-run bit-equality tests; `<=1e-12` parity gates |
| ABI/struct layout drift | host/device mismatch | `struct_size`/`abi_version`, reserved zero fields, fixed-width types, alignment rules, header tests, standalone provider symbol isolation |
| Pinned memory exhaustion / page faults | host stalls/OOM | 512 MiB pinned cap, adaptive chunking, explicit `hipHostMalloc` failure path, pageable fallback only when documented |
| Fake/ambiguous speedup or inverse metric bug | misleading evidence | harness arithmetic invariants, include CPU baseline and N sizes, never claim speedup unless measured; retain honest slower result if true |
| Session concurrency/context misuse | races/UB | one device/context per session, host mutex serialization, no fork sharing, deterministic destroy, explicit docs |
| Scope creep into docking search/claims | scientific/claim risk | scope boundary enforced in ADR and code review; opt-in default off; zero-torch probe tests; all claim flags false |

## 7. Alternatives considered

1. **Keep current per-call upload/batch (status quo).** Pros: already qualified,
   simple failure surface, parity frozen. Cons: measured 16–46× slower than
   Rust CPU on N=10/50/200; per-call H2D/D2H/launch/sync overhead cannot be
   amortized for 1k–10k poses. Decision: keep as compatibility/reference lane,
   do not use as Phase 2 accelerator.
2. **CPU-only persistent scoring (Rust CPU).** Pros: fastest current small
   workload; zero GPU dependency. Cons: does not use the qualified GPU lane
   or persistent receptor/grid; misses VRAM-resident batch target; cannot be
   a fallback for unavailable HIP without violating fail-closed boundary.
   Decision: remains parity oracle/CPU baseline, not a fallback path.
3. **CUDA-only implementation.** Pros: mature ecosystem/tooling on NVIDIA.
   Cons: not available on the qualified RX 6900 XT/gfx1030 ROCm 6.0.2 host,
   breaks platform portability and current ROCm qualification; no HIP parity
   lane. Decision: rejected for this repository/phase.
4. **Device-resident receptor arrays without a 3D grid.** Pros: simpler
   upload/no grid memory. Cons: repeats receptor spatial traversal per pose
   and leaves performance dependent on naive pair loops; may not amortize for
   10k poses. Decision: allow as optional implementation mode behind grid
   descriptor, but baseline includes explicit 3D affinity/surface grid as
   proposed (grid build once per receptor, cached by key); no grid-only
   premature commitment until benchmark comparison during Phase 2b.

## 8. Decision and acceptance criteria

**Decision:** proceed with the opt-in persistent `HipReceptorGridSession`
design for grid-scoring batch acceleration (1,000–10,000 VRAM-resident poses),
while keeping Phase 1 per-call provider and Rust CPU as independent references
and preserving all fail-closed/zero-torch/claim boundaries.

Acceptance criteria for Phase 2 implementation:

1. **Parity:** `hip_safe` and `hip_fast` session batch scores/terms match Rust
   CPU `scorer_v2` and `hip_safe` within `<= 1e-12` max abs/rel across all 8
   terms on documented fixtures and N=1,000/5,000/10,000; repeated runs exact
   (or documented deterministic bit-identical equality).
2. **Residency/streaming:** 1k/5k/10k poses work; at most one host round-trip
   per chunk; deterministic chunking and chunk-vs-unchunked parity; typed
   fail-closed errors on unsupported device/OOM/invalid input; no CPU
   fallback; CPU-only default reports unavailable.
3. **Memory/VRAM:** budget table enforced; cap/chunk planner tested; measured
   host-wide VRAM and pinned memory reported honestly; 2 GiB safety headroom.
4. **Build:** clean-env RPATH (`readelf -d`/`ldd` without `LD_LIBRARY_PATH`)
   and explicit library discovery tests pass; no `/tmp` auto-discovery;
   existing W4/provider tests passing.
5. **Performance/evidence:** benchmark harness reports N=1,000/5,000/10,000
   medians vs current `hip_fast` and Rust CPU 4-thread with arithmetic
   invariants; no unsupported speedup claim; phase report committed with
   hardware/commands/hashes/parity/limitations and all claim flags `False`.
6. **Scope/security:** opt-in default off; user-facing option only on
   score-only batch endpoint and fail-closed 400 when unavailable; zero-torch
   probe; no edits to sealed benchmark tables/numbers; all tests/doc checks
   clean.

## 9. Phase 2 implementation checklist

- [ ] Add `bg_hip_receptor_grid_*` v1 types/constants to provider header
      (careful reserved fields, static ABI layout asserts).
- [ ] Add fail-closed stub symbols and standalone provider exports; verify
      symbol isolation/version script policy.
- [ ] Implement session create/destroy/metadata + receptor upload + 3D grid
      build/upload + cache key handling.
- [ ] Implement device-resident pose buffers (shared topology + heterogeneous),
      pinned host staging ring, streams, chunk planner, VRAM budget guards.
- [ ] Implement scorer_v2 8-term pose kernel, validity/clash diagnostics,
      device top-k; preserve canonical binary64 order in `hip_safe`.
- [ ] Add C ABI unit tests, fixture parity/determinism tests, OOM/chunk tests,
      CPU-only fail-closed/zero-torch tests.
- [ ] Extend Python `HipReceptorGridSession`, doctor/feature probes (default
      off, explicit library path only), API option scope docs/tests.
- [ ] Extend benchmark harness/report for N=1,000/5,000/10,000 vs current
      `hip_fast`/Rust CPU; enforce arithmetic invariants/no false speedup.
- [ ] Rebuild clean `/tmp`-free verification workflow, verify RUNPATH/ldd with
      `env -u LD_LIBRARY_PATH`, run provider/API/HIP tests and docs tests.
- [ ] Commit evidence report + ADR eligibility review; keep claim flags false
      and sealed tables unchanged.

## 10. References

- `benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json` — Phase 1
  hardware, ROCm 6.0.2, device-library hashes, build commands, parity,
  throughput, VRAM, doctor/fail-closed evidence (claim flags false).
- `native/src/hip/README.md`, `native/src/hip/provider.h`,
  `native/src/hip/docking_scorer_v2_affinity.hip`,
  `native/src/hip/scorer_v2_affinity_fast_provider.hip`,
  `native/src/hip/provider.hip`, `native/src/hip/scorer_v2_affinity_stub.cpp`.
- `betelgeuze_engine_v2/docking/hip_affinity_provider.py`,
  `tests/unit/test_step7_hip_rocm.py`,
  `tests/unit/test_step6_w4_hip_provider.py`.
- `native/CMakeLists.txt` (ROCm discovery, RPATH, standalone provider link).
- `BENCHMARK_CARD.md` and sealed Phase 1 reports (unchanged; not replaced by
  this ADR).

## 11. Supersession rationale (Superseded by ADR-0002)

**Status:** `Superseded by ADR-0002`.

**Decision:** do not implement this ADR's persistent score-only
`HipReceptorGridSession` as the Step 9 Wave B accelerator. Replace it with the
GPU-resident ILS search architecture in
`docs/adr/ADR-0002-gpu-resident-ils-rocm.md`.

### 11.1 Score-only 10,000-pose batch end-to-end speedup is 0%

The Phase 2 persistent receptor-grid work was evaluated on the target
score-only 10,000-pose batch workload. The measured **end-to-end speedup was
0%** (`baseline_ms / optimized_ms = 1.000x`; delta `0%`): moving the
score-only ScorerV2 batch kernel to a VRAM-resident receptor grid did not
reduce wall-clock end-to-end time for the batch request. End-to-end cost is
dominated by host-side input preparation, chemistry/topology setup, host-device
transfers and orchestration, while the scoring kernel itself is a small
fraction of the wall time. Amdahl's law bounds the possible E2E gain, and in
the measured harness the device saving was fully offset by residency/transfer
overhead. For real docking pipelines the situation is even less favorable:
end-to-end latency is dominated by ILS conformational search, torsion-tree
kinematics, BFGS minimization, clustering, validation, and rescoring — a
score-only grid batch accelerator leaves all of those on the host and therefore
cannot improve E2E docking speed at all.

### 11.2 The 3D grid vs `1e-12` pairwise parity requirement is self-contradictory

This ADR simultaneously required:

1. scoring poses by trilinearly interpolating a precomputed 3D receptor
   affinity grid (Sections 2 and 3.3), and
2. matching exact pairwise ScorerV2 energies/terms to `<= 1e-12`
   (`hip_safe` binary64 parity language in Sections 3.3 and 8).

These two requirements cannot both hold. A trilinear 3D grid is a discretized
surrogate with `O(h^2)` interpolation error (for `h = 0.30 Å` this is orders of
magnitude larger than `1e-12`), and it deliberately omits the exact pairwise
short-range neighborhood sum (Pauli core is handled separately in the current
CPU grid). Even a binary64 grid cannot reproduce exact pairwise ScorerV2
energy to `1e-12` because the function being evaluated is a different
(approximate) potential. Demanding `1e-12` against exact pairwise `scorer_v2`
while evaluating a 3D grid is therefore a specification contradiction, not an
implementation defect. The honest resolution is a tiered contract, adopted in
ADR-0002:

- **Search surrogate:** `f32` 3D grid evaluated by the Rust `f32` 3D-grid
  evaluator; the GPU kernel's parity oracle is that Rust `f32` grid evaluator
  (deterministic tolerance, not `1e-12` pairwise).
- **Final exact polish / score:** exact continuous `f64` pairwise ScorerV2
  (`polish_bfgs_iters`) on the host CPU, which is the only place `<= 1e-12`
  parity against baseline pairwise `scorer_v2` is required.

### 11.3 Consequences

- Phase 1 per-call `hip_safe`/`hip_fast` provider remains historical evidence
  and is not extended with `HipReceptorGridSession` score-only batch priority.
- Step 9 Wave B targets GPU-resident ILS walkers
  (`1 Workgroup(64 threads) = 1 ILS Walker`, `f32` 3D grid resident in
  VRAM/LDS, MC + 6-DOF/torsion BFGS with zero host round-trips) as specified in
  ADR-0002.
- All claim flags remain `False` (`claim_safe=False`, `calibrated=False`,
  `scientifically_validated=False`, `scientific_validity_green=False`,
  `product_qualified=False`); no speedup or affinity claim from this
  superseded design is promoted.

---

*ADR-0001 is a design proposal for Phase 2; Phase 1 evidence remains the
current qualified state. No scientific or affinity claim is asserted.*
