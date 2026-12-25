# ADR-0002: GPU-Resident ILS Search on ROCm (RX 6900 XT / gfx1030)

- **Status:** Proposed (Step 9 Wave B design; not yet implemented)
- **Date:** 2026-12-25
- **Supersedes:** [ADR-0001](ADR-0001-persistent-receptor-grid-gpu-batch.md) (score-only persistent receptor-grid batch)
- **Decision scope:** GPU-resident ILS docking search (MC + 6-DOF/torsion BFGS) for ScorerV2 `f32` 3D affinity grid on qualified ROCm HIP devices
- **Target hardware:** AMD Radeon RX 6900 XT (`gfx1030`, RDNA 2, 80 CUs / 5,120 stream processors, 16 GB GDDR6, 64 KB LDS per workgroup, wavefront size 64)
- **Claim boundary:** Research/geometric diagnostic only; `claim_safe=False`, `calibrated=False`, `scientifically_validated=False`, `scientific_validity_green=False`, `product_qualified=False`

## Executive summary / 요약

**English.** ADR-0001's score-only persistent receptor-grid batch is superseded:
its measured score-only 10,000-pose batch end-to-end speedup is 0%, and its
requirement that a trilinear 3D grid match exact pairwise ScorerV2 to
`<= 1e-12` is mathematically self-contradictory. ADR-0002 pivots the ROCm lane
from *scoring* to *search*, which is where end-to-end docking wall time is
spent. Wave B designs a two-kernel C ABI: ① `hip_grid_build` builds the
receptor `f32` 3D affinity grid (plus exact flat-cell Pauli-core grid) in VRAM
in **< 2 ms**, and ② `hip_ils_search` runs the entire deterministic ILS
algorithm on device with **1 Workgroup (64 threads) = 1 ILS Walker**: each
workgroup owns a persistent RNG state, torsion state, BFGS inverse Hessian and
coordinate/gradient scratch in registers/LDS, performs Monte-Carlo mutation and
6-DOF + torsion BFGS line-search iterations against the `f32` 3D grid resident
in VRAM/LDS, and writes only final top basins to VRAM. There are **zero host
round-trips** during search; the host launches one kernel and copies back only
the final polished basins (or top-k coordinates) once. The parity oracle is
explicitly the **Rust `f32` 3D grid evaluator** (deterministic grid-search
provenance), not exact pairwise `scorer_v2`; exact `f64` pairwise polishing
stays on the CPU as the final scoring/refinement stage. The feature is opt-in
and fail-closed (no CPU fallback), zero-torch in the product runtime, and makes
no scientific or affinity claim.

**한국어.** ADR-0001의 score-only persistent receptor-grid batch는 supersede된다:
score-only 10k pose batch의 실측 end-to-end speedup이 0%이고, trilinear 3D
grid가 exact pairwise ScorerV2와 `<= 1e-12`로 일치해야 한다는 요구는 수학적으로
자기모순이다. ADR-0002는 ROCm lane을 *scoring*에서 *search*로 전환한다(실제
도킹 E2E 시간은 search에서 소모됨). Wave B는 두 커널 C ABI를 설계한다:
① `hip_grid_build`가 receptor `f32` 3D affinity grid(+ exact flat-cell Pauli
core grid)를 VRAM에 **< 2 ms**에 구축하고, ② `hip_ils_search`는 **1 Workgroup
(64 threads) = 1 ILS Walker**로 전체 deterministic ILS를 디바이스에서
실행한다. 각 workgroup은 RNG 상태, torsion state, BFGS inverse Hessian,
coordinate/gradient scratch를 register/LDS에 상주시키고, VRAM/LDS에 상주하는
`f32` 3D grid에 대해 MC mutation과 6-DOF + torsion BFGS line-search를 수행하며,
탐색 중 **host round-trip은 0회**이다. Parity oracle은 exact pairwise
`scorer_v2`가 아니라 **Rust `f32` 3D grid evaluator**이며, exact `f64` pairwise
scoring/polish는 CPU 최종 단계에 유지한다. 기본 off, fail-closed(CPU fallback
없음), zero-torch, claim flag 모두 `False`를 유지한다.

## 1. Context

### 1.1 Why ADR-0001 was superseded

ADR-0001 proposed caching a receptor 3D affinity grid in VRAM for a score-only
1,000–10,000 pose batch. Two facts invalidate that direction:

1. **0% end-to-end speedup on the target score-only 10k batch.** Wall time was
   dominated by host/orchestration/transfer overhead, and the device kernel was
   not the bottleneck; measured E2E speedup was 0% (`1.000x`). In full docking
   E2E, ILS search + torsion kinematics + BFGS + clustering dominates even
   more, so optimizing score-only batch cannot move E2E needle.
2. **Grid vs `1e-12` pairwise self-contradiction.** A trilinearly interpolated
   3D grid has `O(h^2)` error (`~1e-2` kcal/mol at `h=0.30 Å`), so it cannot
   match exact pairwise ScorerV2 to `<= 1e-12`. ADR-0002 defines the parity
   contract honestly: GPU `f32` 3D grid search is checked against the Rust
   `f32` 3D grid evaluator; exact `f64` pairwise ScorerV2 (`<= 1e-12` vs
   baseline) is preserved only for the CPU final polish/exact rescore.

### 1.2 Step 9 Wave A CPU baseline (what GPU must beat)

Step 9 Wave A optimizes the Rust CPU path (`rust_engine_v2/`): flat CSR spatial
grids (no HashMap), cached Rayon thread pools, receptor 3D grid session cache
(`NativeReceptorGridCache`), `grid_precision="f32"` search grid with `f64`
final polish, and a local `x86-64-v3` (AVX2/FMA) wheel profile for benchmark
hosts while the distributed default remains portable x86-64. On the host
(`AMD Ryzen 9 5900X`, AVX2/FMA available) Wave A measures:
Baseline (SSE2/HashMap) vs Optimized-Portable (CSR+Pool+GridCache+f32) vs
Optimized-AVX2 (x86-64-v3), for the 10-case single-ligand set and a 50-ligand
same-receptor batch. Exact numbers are recorded in
`benchmarks/docking_search_v2/evidence/step9_waveA_cpu_kernel_speedup.json`.
Final Wave A evidence-run medians (`thread_count=4`, `exhaustiveness=8`,
`mc_steps=30`, `n_polish=6`, wall time including grid build/grid-cache
creation): 10-case single-ligand set baseline `1741.102 ms` vs portable
`1342.188 ms` (`1.297x` speedup = baseline/optimized) and AVX2 `1256.178 ms`
(`1.386x`); 50-ligand ESR1 same-receptor batch baseline `6346.119 ms` vs
portable `1218.786 ms` (`5.207x`) and AVX2 `1120.195 ms` (`5.665x`). Exact f64
parity vs frozen baseline is `max |Δscore| = 0.0` on all 10 cases and at
f32-selected top poses; f32 search + f64 polish keeps Top-1 success 5/10 vs
baseline 3/10 on the 10-case diagnostic cohort (RMSD median 3.034 Å portable /
3.361 Å AVX2 vs 3.593 Å baseline). All claim flags remain `False`.
Wave B's GPU break-even must be measured against the faster **Optimized-AVX2**
CPU reference, not only the baseline.

## 2. Scope and non-goals

### In scope

- `hip_grid_build`: receptor `f32` 3D affinity grid construction on device
  (`< 2 ms` target on gfx1030), plus f32 radial table, ligand atom-type
  palette channels, flat-cell Pauli-core grid, and receptor metadata, all
  VRAM-resident.
- `hip_ils_search`: GPU-resident deterministic ILS search with
  `1 Workgroup(64 threads) = 1 ILS Walker`: SplitMix64 RNG per walker,
  torsion-tree forward kinematics, MC mutation, BFGS minimization on 6-DOF
  translation/rotation + torsion tangent coordinates with Armijo backtracking,
  local/global archive clustering, top-basin selection, zero host round-trips
  during search.
- Optional final `f64` pairwise exact polish on CPU host (existing Rust
  `run_rust_ils_docking` Stage 3 code path), receiving only final basin states
  from GPU.
- C ABI versioned structs, fail-closed stubs, build/RPATH wiring, Python
  provider session API, doctor/feature probes, parity/determinism/speed
  benchmark harness.
- Memory layout and LDS budget enforcement; deterministic ordering.

### Explicit non-goals

- No score-only batch endpoint acceleration (superseded ADR-0001).
- No GPU exact `f64` pairwise scorer requirement; no `1e-12` grid parity claim.
- No automatic CPU fallback if HIP unavailable/error (fail-closed with typed
  error), no torch import in product runtime.
- No claim promotion; all claim flags remain `False`.
- No neural rescoring / conformer generation / chemistry gate on GPU in Wave B.

## 3. Architecture: two kernels, zero host round-trips

### 3.1 Kernel ① `hip_grid_build` (< 2 ms target)

Inputs (host→device H2D once per receptor):
- Active receptor heavy atoms within grid bounding box + `r_cut`: SoA arrays
  `coords_f32[N_rec_recv][3]`, `radii_f32`, `vdw_f32`, `flags_u8` (hydrophobic,
  donor, acceptor, metal), plus `rec_type_id_u16` or type-indexed compact list.
- Receptor all-atom electrostatic arrays are **not** needed for grid build:
  the 3D affinity grid lane is V2-Base-ND only (`directional_hbond=false`,
  `w_elec=0`), same as CPU `ReceptorAffinityGrid::build`.
- Grid geometry: `origin[3]`, `dims[3]` (`nx, ny, nz`), `spacing` (`0.30 Å`
  default), `margin=3.0`, `r_on=6.5`, `r_cut=8.0`, `w_g1..w_hb`,
  `soft_rep_scale`, `core_vdw_ratio=0.77`, `w_core=80.0`; ligand atom-type
  palette keys (radius/is_hyd/is_donor/is_acceptor) for the channels to build
  (standard palette prebuilt once; exotic types lazily appended).
- Precomputed radial lookup table `[n_rec_types][n_lig_types][n_bins] f32`
  (`RADIAL_TABLE_DR = 0.005 Å`, `n_bins = ceil(r_cut/0.005)+2 ≈ 1602`) built
  once on host or in a small device prologue; `n_rec_types × n_lig_types` is
  small (typically < 40 × 20 × 1602 × 4 B < 5 MB).

Device work:
- Parallelize over `z` slices (or 2D workgroups over `(iz, iy)`): each
  workgroup builds a tile of all requested ligand-type channels by iterating
  the receptor atoms active in that slice and accumulating the exact CPU
  trilinear-build arithmetic in `f32`: for each receptor atom and grid voxel
  within `r_cut`, `r = sqrt(dx^2+dy^2+dz^2)`, bin/frac from 1D table, add
  `(1-frac)*tbl[bin] + frac*tbl[bin+1]`, then apply smooth saturation cap
  `400 + 100*tanh((E-400)/100)` for `E > 400` kcal/mol.
- Launch a second tiny kernel (or fuse) to build the exact flat-cell Pauli
  Core grid: 3.2 Å cells, CSR `cell_offsets` + `atom_indices` + SoA
  coords/vdw for non-metal receptor heavy atoms inside padded grid box.
- Write grid header (`origin`, `dims`, `spacing`, `n_lig_types`,
  `lig_type_of_heavy[n_heavy]`, `precision=f32`) and device pointers into a
  `bg_hip_receptor_grid` handle.
- **Target: < 2 ms** on RX 6900 XT for typical pocket grids (~60^3–120^3
  voxels, ~6–20 channels, ~1,500–6,000 active receptor atoms). Benchmark
  separately from first-call allocations (persistent workspace warm).

### 3.2 Kernel ② `hip_ils_search` (1 Workgroup = 64 threads = 1 ILS Walker)

Launch configuration:
- `gridDim.x = exhaustiveness` (number of independent ILS walkers; e.g.
  `exhaustiveness ∈ {4, 8, 16, 24, 32, 64}`, capped ≤ 64 walkers per launch
  or tiled in `waves` if needed); `blockDim.x = 64` (one AMD wavefront)
  = 1 walker. Each workgroup is self-contained and deterministic from
  `master_seed` and `walker_id` (exact SplitMix64 seed mixing matching Rust
  `worker_seed`), so results are invariant to CTA scheduling and wave count.
- Shared memory per workgroup (LDS ≤ 64 KB, target ≤ 40 KB to permit >1 CTA
  resident per CU when occupancy helps):
  - ligand topology cache: to give each workgroup independent topology access
    without reloading, either bind topology in VRAM/L2 (read-only, shared
    across CTAs) or stage compact arrays in LDS (bonds, rotatable bonds,
    heavy mask, tree parent/axis/own atoms, atom type ids, charges not needed
    for grid) — typically 1–4 KB for ≤ 80 heavy atoms / ≤ 16 rotors;
  - per-walker state: `TorsionState` (translation 3f + quaternion 4f +
    `torsions[n_rot]`), `RNG` state, `TorsionScratch` (coords `[n_atoms][3]`
    f32, forces/torques), `TorsionTree` node transforms (r_nodes, o_nodes,
    u_axes; ~n_nodes*[3x3+3+3] f32), gradient `[6+n_rot]`, candidate/next
    states;
  - BFGS workspace: inverse Hessian `(6+n_rot)^2 f32` (for 16 rotors:
    22²×4 = 1.9 KB; for 32 rotors: 38²×4 = 5.8 KB), `s`, `y`, `hy`, `p`,
    `g`, `g_new` vectors (~0.6 KB), line-search scratch;
  - archive: top `local_archive_cap=20` basin coordinates/states/energies in
    LDS if budget allows (20 × (n_atoms*3*4 + state*4 + score) ≈ 20 ×
    (150*12 + 100) ≈ 38 KB for 150 atoms — tight; default store archive in
    per-walker VRAM slice and keep only current best basins in LDS; choose
    based on `n_atoms/n_rot` template variant).
  - LDS tile cache for grid lookups (optional fast path): a 3D grid is too
    large for full LDS residency (typical `60^3 × 8 types × 4 B = 6.9 MB`,
    `120^3 × 20 types × 4 B = 138 MB`), so the **full `f32` grid is resident
    in VRAM**; a workgroup may stage a sliding z/y tile or rely on L1/L2/
    Infinity-Cache for sparse trilinear corner reads. The design contract is:
    grid is VRAM-resident; hot radial table + ligand-type metadata and any
    tile fit in LDS; no host memory access during search.
- Work per walker (exactly mirroring Rust `run_rust_ils_docking` Stage 2):
  - deterministic random initial state (or guided seeds for `walker_id <
    guided_seed_count`);
  - initial BFGS (`mc_bfgs_iters`, tolerance `1e-4`, line-search `8`);
  - loop `step = 1..=mc_steps`: `mutate_state` (15% concerted move when
    `n_rot >= 6`, else translation/rotation/single-torsion mutation), BFGS
    optimize, Metropolis accept with `KB_T_KCAL=1.2`, archive promising local
    minima by heavy-atom RMSD (`cluster_rmsd=1.0 Å`, `local_archive_cap=20`);
  - each energy/gradient evaluation:
    1. torsion-tree forward kinematics (heavy atoms only fast path; exact
       same tree math/trig as Rust `torsion_tree.rs`, with f32 search
       geometry);
    2. `f32` 3D trilinear grid lookups per heavy atom + exact flat-cell
       Pauli-core add; heavy-atom gradients;
    3. `f32` 1D radial internal table (`INT_TABLE_DR=0.005`) + heavy 1-4
       Pauli guard + zero-inside soft box wall;
    4. project Cartesian gradient to `(translation 3, rotation 3, torsions
       n_rot)` tangent space exactly like Rust `project_gradient_heavy`;
  - BFGS update in `f32` (dense inverse Hessian, Armijo backtracking,
    steepest-descent retry, torsion wrap to `[-pi, pi)`).
- All 64 threads cooperate within one walker:
  - Thread 0 (lane 0) or all lanes redundantly maintain small state? Better:
    parallelize energy/gradient over ligand heavy atoms: each lane evaluates
    a stride of heavy atoms (grid lookup + Pauli + internal pairs), the 64-lane
    workgroup reduces energies/gradients via LDS/wavefront shuffle
    (`__shfl`/`ds_swizzle` or LDS tree) deterministically in fixed atom order
    to match Rust f32 accumulation order as closely as possible; BFGS matrix
    ops (dim ≤ ~40) parallelized across lanes in row-striped fashion; torsion
    FK tree traversal parallelized across atoms/nodes with fixed-order
    reduction. For small ligands (`n_heavy < 64`), inactive lanes mask out.
  - Deterministic reduction order: fixed lane-strided partial sums reduced in
    fixed lane order; no atomics/float nondeterminism; repeated runs must be
    bit-identical on the same device/driver.
- Output (VRAM): per-walker archive entries + final selected basins/poses
  (or top-k basin states + energies). Host copies only final small result
  buffer (top basins, ≤ n_polish poses) once after kernel completion; optional
  Stage 3 exact `f64` pairwise BFGS polish runs on CPU and remains the
  authoritative total score.

### 3.3 Memory layout (VRAM and LDS) on RX 6900 XT (16 GB)

Let `nx,ny,nz` grid dims, `n_lt` ligand channels, `n_heavy` ligand heavy atoms,
`n_rec` active receptor atoms in grid box, `n_rot` rotors, `d = 6+n_rot`.

**VRAM (persistent grid session + scratch):**

| Buffer | Shape / type | Typical (60³, 8 types, 1.5k rec) | Large (120³, 20 types, 6k rec) |
|---|---:|---:|---:|
| Smooth 3D grid (channel-major `[lt][z][y][x]`) | `n_lt * nx*ny*nz * f32` | 6.9 MB | 138.2 MB |
| Radial 1D table | `n_rec_types*n_lt*n_bins*f32` | ~0.6 MB | ~5 MB |
| Pauli grid CSR (offsets + atoms + coords + vdw) | `n_cells+1 u32 + n_rec*(u32+4*f32)` | ~0.02 MB | ~0.2 MB |
| Receptor metadata / headers | few KB | < 1 MB | < 1 MB |
| Ligand topology/problem (per batch, shared) | bonds/rotors/tree/mask/type ids | < 0.1 MB | < 0.5 MB |
| Per-walker archive (if in VRAM) | `exh * 20 * (n_atoms*3 + state)*f32` | ~0.3 MB | ~1 MB |
| Output basin buffer (n_polish) | `n_polish * n_atoms*3 f32` + states | ~0.05 MB | ~0.2 MB |
| **Persistent + search total** | | **< 12 MB** | **< 150 MB** |

Even the largest grid uses < 1% of 16 GB VRAM; 16 GB leaves ample headroom.
Grid is stored channel-major `[lt][z][y][x]` (or `[z][y][x][lt]` for
multi-type coalesced atomic accumulation; choose layout via benchmark) and
accessed with trilinear 8-corner loads; `origin/dims/inv_spacing` stored in
constant/`__constant__` or passed as kernel args. Use `f32` grid (per ADR-0002
parity tier); optional `f64` grid only if future exactness study needs it but
not required for search.

**LDS per workgroup (64 threads, limit 64 KB, target ≤ 40 KB):**

| Item | Formula | 10 rotors, 80 heavy | 16 rotors, 150 heavy |
|---|---:|---:|---:|
| BFGS inverse Hessian `H_inv` | `d*d*4` | 16²*4 = 1.0 KB | 22²*4 = 1.9 KB |
| BFGS vectors (`g,g_new,p,s,y,hy`) | `6*d*4` | 0.38 KB | 0.53 KB |
| Torsion state/candidates (3) | `3*(7+n_rot)*4` | 0.2 KB | 0.3 KB |
| TorsionScratch coords | `n_atoms*3*4` | 1.0 KB | 1.8 KB |
| Tree node transforms `r_nodes/o_nodes/u_axes` | `n_nodes*(9+3+3)*4` | ~4 KB | ~8 KB |
| Cartesian gradients/forces | `n_atoms*3*4` | 1.0 KB | 1.8 KB |
| Reduction scratch / assorted | fixed ~2 KB | 2 KB | 2 KB |
| **Subtotal (no archive in LDS)** | | **~8.6 KB** | **~16.3 KB** |
| Optional LDS archive (if fit) | `cap * (coords+state)` | 20*~1.1KB = 22 KB (only ≤ ~16 KB free) -> use VRAM | VRAM |

Therefore archive lives in VRAM for large ligands; small ligands may keep it
in LDS to avoid global traffic. Two to four workgroups can be resident per CU
for small ligands (LDS ~8–16 KB/CTA) and 1–2 for large ones. Register pressure
target ≤ 128 VGPR/thread (RDNA2 has 256 VGPR/thread max, 1024 VGPR/wave); use
templated/specialized kernels for small vs large `n_rot`/`n_atoms` if needed.

### 3.4 Numerics and parity oracle

- GPU search path uses `f32` positions/energies/gradients for speed, matching
  the CPU Wave A `grid_precision="f32"` search mode; **exact `f64` pairwise
  polish stays on CPU** (`polish_bfgs_iters`) and remains the final score.
- **Parity oracle = Rust `f32` 3D-grid evaluator** (native `ReceptorAffinityGrid`
  with `grid_precision="f32"` + `GridPrecision::F32` internal table). Required
  checks:
  - Grid build parity: GPU `hip_grid_build` channels vs Rust f32 grid channels
    at sampled/all voxels: `max |ΔE| <= 1e-4` kcal/mol absolute (or
    documented f32 deterministic tolerance) and `max rel <= 1e-4`; `f32`
    arithmetic order difference may exceed binary exactness, so tolerance is
    explicit non-1e-12 and documented. Alternatively force matching accumulation
    order for bit-exact grid build if feasible.
  - Energy/gradient parity at fixed poses: GPU `hip_ils_search` single-eval
    diagnostic vs Rust f32 grid evaluator: `max |ΔE| <= 1e-3` kcal/mol and
    gradient finite-difference consistency; deterministic repeated runs
    bit-identical (or documented exact equality) per device.
  - Search quality non-regression: Top-1 exact-f64 score / RMSD distribution
    on CASF/unseen sample compared to CPU Wave A optimized f32 search; GPU
    must not degrade success rate or RMSD beyond pre-registered tolerance.
  - **Not** required: grid kernel matches exact pairwise `scorer_v2` to
    `<= 1e-12` (explicitly rejected as self-contradictory in ADR-0001 §11.2).
- Twist/flip/coordinate conventions must match Rust `torsion_tree.rs` exactly
  (quaternion multiplication `quat_exp(domega) * q`, translation update,
  torsion wrap `[-pi, pi)`), and mutation/seed logic must match Rust
  `ils_search.rs` for deterministic parity where possible.

### 3.5 C ABI sketch (versioned, C-compatible, fail-closed)

All structs start with `uint32_t struct_size; uint32_t abi_version;` reserved
zero fields; fixed-width types; no C++ ABI in public header; version script
exports only `bg_hip_*`; standalone stub returns typed unavailable errors on
CPU-only builds (no CPU fallback).

```c
#define BG_HIP_ABI_VERSION 2u
#define BG_HIP_GRID_MAX_DIMS 512u
#define BG_HIP_ILS_MAX_WALKERS 64u
#define BG_HIP_ILS_MAX_ROTORS 64u
#define BG_HIP_ILS_MAX_ATOMS 256u

typedef enum {
  BG_HIP_OK = 0,
  BG_HIP_ERR_UNAVAILABLE = 1,
  BG_HIP_ERR_INVALID_ARG = 2,
  BG_HIP_ERR_OOM = 3,
  BG_HIP_ERR_HIP = 4,
  BG_HIP_ERR_NOT_SUPPORTED = 5
} bg_hip_status;

typedef struct {
  uint32_t struct_size;      /* sizeof(bg_hip_grid_params) */
  uint32_t abi_version;      /* BG_HIP_ABI_VERSION */
  const float* rec_coords;   /* [n_rec][3], host pointer */
  const float* rec_radii;    /* [n_rec] */
  const float* rec_vdw;      /* [n_rec] */
  const uint8_t* rec_flags;  /* [n_rec]: bit0 hyd, bit1 donor, bit2 acceptor, bit3 metal */
  uint32_t n_rec;
  double origin[3];
  uint32_t dims[3];          /* [nx,ny,nz] */
  double spacing;
  double r_on, r_cut;
  double w_g1, w_g2, w_rep, w_hyd, w_hb;
  double soft_rep_scale, core_vdw_ratio, w_core;
  const float* lig_type_radii;   /* [n_lt] */
  const uint8_t* lig_type_flags; /* [n_lt]: bit0 hyd, bit1 donor, bit2 acceptor */
  uint32_t n_lt;
} bg_hip_grid_params;

typedef struct bg_hip_receptor_grid bg_hip_receptor_grid; /* opaque device handle */

bg_hip_status bg_hip_grid_build(
    const bg_hip_grid_params* params,
    bg_hip_receptor_grid** out_grid,
    uint64_t* out_grid_bytes,
    float* out_build_ms,
    char* err_buf, size_t err_buf_len);

void bg_hip_grid_destroy(bg_hip_receptor_grid* grid);

typedef struct {
  uint32_t struct_size;
  uint32_t abi_version;
  const float* ref_coords;      /* [n_atoms][3] */
  uint32_t n_atoms;
  const uint8_t* heavy_mask;    /* [n_atoms] */
  const uint32_t* bonds;        /* [n_bonds*2] */
  uint32_t n_bonds;
  const uint32_t* rotatable_bonds; /* [n_rot*2] */
  uint32_t n_rot;
  const float* box_center;      /* [3] */
  const float* box_half;        /* [3] */
  double grid_spacing;
  double grid_margin;
  uint64_t master_seed;
  uint32_t exhaustiveness;
  uint32_t mc_steps;            /* 0 = auto per Rust n_rot heuristic */
  uint32_t mc_bfgs_iters;       /* default 30 */
  uint32_t cluster_rmsd_milli;  /* 1.0 A in milli-Angstrom */
  uint32_t local_archive_cap;   /* default 20 */
  const float* guided_seeds;    /* [n_guided][7] or NULL */
  uint32_t n_guided_seeds;
} bg_hip_ils_params;

typedef struct {
  uint32_t struct_size;
  uint32_t abi_version;
  bg_hip_receptor_grid* grid;   /* built once per receptor, cached on host */
  /* ligand topology/problem fields as above (ref_coords, heavy_mask, bonds,
     rotatable_bonds, n_rot, box, seed, exhaustiveness, mc_steps, bfgs_iters,
     guided_seeds) */
} bg_hip_ils_problem;

typedef struct {
  uint32_t struct_size;
  uint32_t abi_version;
  uint32_t n_basins;
  const float* basin_coords;    /* [n_basins][n_atoms][3] device->host copied once */
  const float* basin_translation; /* [n_basins][3] */
  const float* basin_quaternion;  /* [n_basins][4] */
  const float* basin_torsions;    /* [n_basins][n_rot] */
  const float* basin_grid_energy; /* [n_basins] */
  const uint32_t* basin_worker_id;
  const uint32_t* basin_step_id;
  float kernel_ms;
} bg_hip_ils_result;

bg_hip_status bg_hip_ils_search(
    const bg_hip_ils_problem* problem,
    bg_hip_ils_result** out_result,
    char* err_buf, size_t err_buf_len);

void bg_hip_ils_result_destroy(bg_hip_ils_result* result);
```

- `hip_grid_build` returns grid handle owned by host session; multiple ligand
  problems can reuse the same grid handle (amortizes <2 ms build across
  multi-ligand batch / repeated searches).
- `hip_ils_search` performs exactly one kernel launch (or a small fixed
  wave loop if `exhaustiveness > 64`), synchronizes once, copies back the
  final basin state buffer once; no host callbacks/round-trips during MC/BFGS.
- Error paths fail closed (`BG_HIP_ERR_UNAVAILABLE` if no qualified ROCm
  device / stub build; no CPU fallback). Validate all pointers/lengths/limits
  before device work; reject `n_rot > 64`, `n_atoms > 256`, invalid grid dims,
  NaN/Inf, oversize input.

### 3.6 Python provider and product integration

- `betelgeuze_engine_v2/docking/hip_ils_provider.py` (new, lazy-imported,
  zero-torch): `HipReceptorGridSession`, `hip_ils_search(...)`, parity/self-test
  helpers; returns explicit `unavailable` typed error on CPU-only.
- Doctor/feature probe: new `hip_ils_batch` / `hip_ils` status default-off,
  fail-closed, with `backend_id`/ROCm/gfx1030 metadata; existing
  `rust_native_cpu`/`hip_batch` status untouched.
- API/pipeline option opt-in only (e.g. `search_backend="rust_ils" |
  "hip_ils"`), rejected fail-closed with HTTP 400 if unavailable; never
  default. If pipeline adapter file is outside Wave B ownership, report to
  coordinator before editing.
- Keep existing `run_rust_ils_docking` API/defaults unchanged; GPU path
  returns same pose dictionary schema (translation, quaternion, torsions,
  coordinates, grid_energy, worker_id, step_id, score_terms from exact CPU
  polish) so downstream code/UI unchanged.

## 4. Break-even benchmark plan (RX 6900 XT, gfx1030, ROCm 6.0.2)

### 4.1 Metrics and arithmetic

All timings wall-clock `perf_counter` (outer) + HIP events (inner), warm
repeats `R>=5`, report median [min, max]; never invert speedup:
`speedup = baseline_ms / optimized_ms`, `cpu_over_gpu = cpu_ms / gpu_ms`,
`gpu_over_cpu = gpu_ms / cpu_ms`; label clearly.

Measure separately:
- `t_grid_build_ms`: host `hip_grid_build` call wall time including H2D input
  and kernel (target `< 2 ms`); warm device/workspace.
- `t_grid_reuse_ms`: per-ligand grid handle reuse overhead (host descriptor
  update + launch; expected µs–0.2 ms).
- `t_search_gpu_ms`: kernel wall time including launch + one D2H result copy;
  `t_kernel_only_ms` via HIP events.
- `t_polish_cpu_ms`: exact `f64` Stage 3 polish on final basins (host).
- `t_e2e_gpu_ms = t_grid_build (amortized) + t_search_gpu + t_polish_cpu`;
  `t_e2e_cpu_ms = baseline/optimized CPU run_rust_ils_docking` (same grid
  spacing/precision f32, same seed/exhaustiveness/mc_steps/n_polish/threads).

### 4.2 Break-even model

GPU wins E2E only when:
`t_grid_build / B_ligands + t_search_gpu + t_polish_gpu_transfer < t_search_cpu + t_polish_cpu`
where `B_ligands` is same-receptor batch reuse count. Because CPU AVX2 Wave A
optimized search is fast, expected break-even is at larger `exhaustiveness`
(≥16–32), high rotor counts (`n_rot >= 6`), multiple ligands sharing one
receptor grid, or repeated reseeding runs; small ligands/exhaustiveness may
remain CPU-faster. Plan sweep:
- Single-ligand CASF cases (`1gpk`, `1h23`, `3ag9` + 7 documented cases):
  `exhaustiveness ∈ {4, 8, 16, 24}`, `mc_steps ∈ {auto, 0?}`; record CPU
  Optimized-Portable, CPU Optimized-AVX2, GPU candidate (with/without final
  CPU polish).
- Same-receptor 50-ligand batch (from Wave A 50-ligand set): `B=50` grid reuse;
  measure `t_grid_build` once vs 50 searches; aggregate throughput and E2E.
- Scale-out: exhaustiveness 32/64 on high-rotor subset to locate crossing.
- Parity gates (before timing claims): grid parity (Rust f32 grid vs GPU),
  fixed-pose eval parity, top-1 exact-f64 score/RMSD non-regression on cohort;
  report failed gates; do not claim speedup if parity fails.
- Stop/go: proceed to Wave C production integration only if GPU E2E beats
  Optimized-AVX2 CPU by a pre-registered margin on at least one documented
  regime (e.g. ≥1.5× on high-rotor multi-ligand, or ≥1.2× on 10-case set)
  with non-regressed Top-1/RMSD; otherwise keep CPU default and report honest
  no-gain (like ADR-0001 did).

### 4.3 Required evidence artifacts (Wave B)

- `benchmarks/docking_search_v2/evidence/step9_waveB_hip_ils_rocm.json` (exact
  path to be coordinated with other Wave B workers; do not overwrite w1/w2/w4
  files): hardware/ROCm/device libs SHA-256, build commands, grid build ms,
  kernel ms, E2E speedups (baseline CPU / AVX2 CPU / GPU), Top-1/RMSD cohort
  sample sizes, parity max ΔE/Δgrad vs Rust f32 oracle, exact CPU polish
  parity (max |Δscore| vs baseline native on same GPU-selected coords if
  applicable), VRAM/LDS usage, limitations, all claim flags `false`.
- Unit/integration tests: C ABI validation/fail-closed stub tests on CPU-only
  (must pass without ROCm), provider fail-closed/zero-torch tests, GPU tests
  skip/fail-closed when device absent, parity tests on device.

## 5. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| GPU search slower than AVX2 CPU at small exhaustiveness | no adoption / false claims | break-even sweep; honest reporting; keep CPU default; opt-in only |
| LDS overflow / low occupancy for large ligands | spills to local memory, slow | templated kernels per `n_rot`/`n_atoms`; archive in VRAM; explicit LDS budget tests/static sizes |
| f32 accumulation differences vs Rust f32 oracle | parity drift | fixed lane-order reduction, no atomics; define explicit f32 tolerance (not 1e-12); deterministic repeat tests |
| ROCm 6.0.2/gfx1030 portability/loader issues | unavailable/wrong device | reuse Step 7 gating/RUNPATH patterns (no LD_LIBRARY_PATH), explicit device/lib checks, fail-closed stub |
| Zero host round-trips violated by lazy debug/validation | stalls | validate all args on host before launch; no host callbacks/device malloc in inner loop; event/wall timing audit |
| Scope creep/claim inflation | scientific risk | ADR-0002 parity tier explicit; exact f64 polish CPU; claim flags false; zero-torch tests |
| Grid build > 2 ms on large receptors | setup dominates | benchmark <2 ms target on documented pocket grids; report per-case build time and amortization; if >2 ms document honestly |

## 6. Alternatives considered

1. **ADR-0001 persistent score-only grid batch** — superseded (0% E2E on 10k
   score-only batch; grid vs 1e-12 self-contradiction).
2. **GPU exact f64 pairwise ScorerV2 polish** — would satisfy 1e-12 directly
   but poor GPU utilization/low arithmetic intensity and loses CPU AVX2
   optimized exact polish; keep exact polish on CPU. Rejected for Wave B.
3. **GPU only MC (coarse poses) then full CPU BFGS** — avoids GPU BFGS but
   keeps CPU search bottleneck and host transfers; rejected because Wave B
   target is zero host round-trips during MC+BFGS.
4. **CUDA/other vendor implementation** — target host is RX 6900 XT/gfx1030
   ROCm 6.0.2; rejected for Wave B.

## 7. Decision and acceptance criteria

**Decision:** adopt GPU-resident ILS (`hip_grid_build` < 2 ms +
`hip_ils_search`, 1 Workgroup(64 threads)=1 ILS Walker, f32 3D grid in
VRAM/LDS, zero host round-trips, parity oracle = Rust f32 3D grid evaluator,
CPU exact f64 final polish) as Wave B ROCm architecture, superseding
ADR-0001.

Acceptance criteria:
1. `hip_grid_build` verified on gfx1030 with measured build time reported
   (target < 2 ms on documented pocket grids) and grid parity vs Rust f32 grid
   oracle within documented tolerance.
2. `hip_ils_search` executes MC + 6-DOF/torsion BFGS entirely on device with
   zero host round-trips; deterministic repeated runs; C ABI fail-closed stub
   tests pass on CPU-only; zero-torch provider tests pass.
3. Top-1 success rate / RMSD non-regression vs CPU Wave A optimized f32 search
   on documented cohort (exact f64 final polish intact, `max |Δscore| <= 1e-12`
   for exact polish vs baseline native where coords identical).
4. Break-even benchmark evidence committed with honest `speedup =
   baseline_ms/optimized_ms` (never inverted), CPU AVX2 reference, cohort sizes,
   hardware/ROCm hashes, limitations, claim flags `false`.
5. Opt-in default-off integration; existing Rust/Python API defaults preserved;
   no modifications to frozen baseline native module; no torch.
