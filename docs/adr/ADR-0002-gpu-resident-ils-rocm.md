# ADR-0002: Batch-Primary GPU-Resident ILS Search on ROCm (RX 6900 XT / gfx1030)

- **Status:** Proposed (Step 9 Wave B design; Revision 3 batch-primary heterogeneous ABI & CPU-flattened FastInternalTable parity fix; not yet implemented)
- **Version:** Revision 3 — ABI v3 (`BG_HIP_ABI_VERSION 3u`)
- **Date:** 2026-12-25 (initial 2026-12-25; Revision 2 2026-12-25; Revision 3 2026-12-25)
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
spent. Wave B designs two device kernels:

1. **`hip_grid_build`** builds the receptor `f32` 3D affinity grid (plus the
   exact flat-cell Pauli-core grid and receptor metadata) in VRAM in
   **< 2 ms**. Receptor upload carries the Wave B **#5A** consensus `rec_flags`
   bitmap: bits 0–2 keep hydrophobic/donor/acceptor, bit 3 (`0x08`) is
   `is_metal` (Zn/Mg/Fe/Ca metal-coordination channel), and bit 4 (`0x10`) is
   `is_binding_water` (explicit binding-site water channel).
2. **`bg_hip_ils_search_batch`** is the **primary Wave B ABI**:
   `gridDim.x = total_workgroups = sum_l per_ligand_exhaustiveness[l]`
   (reducing to `num_ligands * exhaustiveness` in the uniform-`E` special case;
   e.g. 16–64 ligands × 16 walkers = **256–1,024 workgroups in one kernel
   launch**; across 80 CUs this is 3.2–12.8 workgroups/CU to hide GDDR6
   latency, and a 200-ligand × 16 walker batch is 3,200 workgroups in one
   launch with **one host sync instead of 200 launches/syncs**). Explicit
   per-walker mapping arrays (`walker_ligand_id[total_workgroups]`,
   `walker_local_id[total_workgroups]`) plus per-ligand budgets
   (`per_ligand_exhaustiveness[num_ligands]`, `per_ligand_mc_steps[num_ligands]`)
   support **heterogeneous batches in a single launch**, matching Rust
   `ils_search.rs` auto-promotion verbatim (`mc_steps == 0 && exhaustiveness >= 12 && n_rot >= 6 -> effective_exhaustiveness = exhaustiveness.max(24)`
   plus per-ligand `effective_mc_steps`, e.g. `1gpk: 16` alongside `1a30/3ag9/3bv9: 24`).
   One workgroup (64 threads = one AMD wavefront) is exactly one ILS Walker:
   it owns a persistent RNG state, torsion state, BFGS inverse Hessian and
   coordinate/gradient scratch in registers/LDS, runs MC + 6-DOF/torsion BFGS
   against the `f32` 3D grid resident in VRAM/LDS, and writes only final top
   basins to VRAM. There are **zero host round-trips** during search.
   The **single-ligand `bg_hip_ils_search` entry point is redefined as a
   lightweight `num_ligands=1` wrapper** over the batch kernel for
   high-exhaustiveness (`e >= 64`) runs or diagnostics. It is honestly
   documented that single-ligand `e=16` yields only 16/80 CUs = **20% CU
   occupancy**, which is why it is not the primary production path.
3. **Flattened ligand/torsion topology and `FastInternalTable` are uploaded from Rust CPU once.**
   The ABI carries the Rust-CPU-built flattened TorsionTree SoA arrays
   (`node_parent`, `node_axis_atom_a`, `node_axis_atom_b`,
   `node_atom_offsets`, `node_atom_indices`, `node_dfs_order`,
   `heavy_coords_init`, `atom_to_node`, `num_rotatable_bonds`), the receptor
   channel/Pauli arrays (`lig_heavy_vdw`, `lig_type_of_heavy`), the
   **CPU-precomputed flattened `FastInternalTable`** (`internal_pair_i`,
   `internal_pair_j`, `internal_pair_table_base`, plus 1D `f32` `(E, dE/dr)`
   tables `internal_table_e` / `internal_table_de_dr` encoding all 4 Rust
   internal-pair attributes `r_sum`, `r_core`, `is_hyd`, `is_hb` with zero GPU
   recomputation), and the exact heavy 1-4 Pauli core guard (`pair_14_i`,
   `pair_14_j`, `pair_14_r_core`), with batch `ligand_offsets` and companion
   offsets. **No raw topology edge lists are accepted and no C++
   `TorsionTree builder` duplicate implementation exists**; the Rust CPU tree
   and `FastInternalTable` are the single source of truth and their flattened
   SoA arrays are uploaded directly to VRAM.
4. **ABI constants:** `BG_HIP_ILS_MAX_WALKERS = 256u`,
   `BG_HIP_ILS_MAX_WALKERS_PER_LIGAND = 256u`,
   `BG_HIP_ILS_MAX_BATCH_WORKGROUPS = 4096u`,
   `BG_HIP_ILS_MAX_BATCH_LIGANDS = 256u`.
5. The parity oracle is explicitly the **Rust `f32` 3D grid evaluator**
   (deterministic grid-search provenance), not exact pairwise `scorer_v2`;
   exact `f64` pairwise polishing stays on the CPU as the final
   scoring/refinement stage. The feature is opt-in and fail-closed (no CPU
   fallback), zero-torch in the product runtime, and makes no scientific or
   affinity claim.

**한국어.** ADR-0001의 score-only persistent receptor-grid batch는 supersede된다:
score-only 10k pose batch의 실측 end-to-end speedup이 0%이고, trilinear 3D
grid가 exact pairwise ScorerV2와 `<= 1e-12`로 일치해야 한다는 요구는 수학적으로
자기모순이다. ADR-0002는 ROCm lane을 *scoring*에서 *search*로 전환한다.
Wave B는 두 디바이스 커널을 설계한다: ① `hip_grid_build`가 receptor `f32`
3D affinity grid(+ exact flat-cell Pauli core grid)를 VRAM에 **< 2 ms**에
구축하며(#5A `rec_flags` 비트맵: bit 3 `is_metal`, bit 4 `is_binding_water`),
② **`bg_hip_ils_search_batch`를 primary Wave B ABI로 확립**하여
`gridDim.x = total_workgroups = sum_l per_ligand_exhaustiveness[l]`(균일 `E` 시 `num_ligands * exhaustiveness`; 16–64 ligands × 16 walkers =
**256–1,024 workgroups in one launch**, 80 CUs 기준 3.2–12.8 WG/CU; 200
ligands × 16 walkers = 3,200 WG를 one launch/one host sync로 실행)로
workgroup당 1 ILS Walker(64 threads = 1 wavefront)를 실행한다. 이기종 배치에서 Rust `ils_search.rs`의 `n_rot >= 6` 자동 승격(`effective_exhaustiveness = exhaustiveness.max(24)`)과 리간드별 `effective_mc_steps`를 1회 런치로 정확히 맞추기 위해 `per_ligand_exhaustiveness`, `per_ligand_mc_steps`, `walker_ligand_id`, `walker_local_id` 매핑 배열을 제공한다. 단일 리간드
`bg_hip_ils_search`는 `num_ligands=1` wrapper로 재정의하며, single-ligand
`e=16`은 16/80 CU = **20% occupancy**에 불과함을 명시한다. TorsionTree 및 `FastInternalTable`은
Rust CPU에서 한 번 구축한 flattened SoA(`node_parent`, `node_axis_atom_a`,
`node_axis_atom_b`, `node_atom_offsets`, `node_atom_indices`,
`node_dfs_order`, `heavy_coords_init`, `atom_to_node`,
`num_rotatable_bonds`)와 ligand scorer/내부 테이블 배열(`lig_heavy_vdw`,
`lig_type_of_heavy`, `internal_pair_i/j/table_base` + 1D `f32` `(E, dE/dr)` 테이블 `internal_table_e`/`internal_table_de_dr`, 1-4 Pauli core `pair_14_i/j/r_core`)를
`ligand_offsets`와 함께 업로드하며, C++ `TorsionTree` 및 내부 테이블 중복 계산과 raw
topology edge list 입력은 제거한다. Parity oracle은 exact pairwise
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
   more, so optimizing score-only batch cannot move the E2E needle.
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
hosts while the distributed default remains portable x86-64. The Wave A Turn 2
adversarial review correction labels the original ultra-fast workload
`fast_screening_mc30` (`exhaustiveness=8, mc_steps=30, n_polish=6,
thread_count=4`, grid-cache dominated: baseline grid build is ~70.2% of wall
and the 5.21×/5.67× batch speedups belong to that screening workload only)
and adds the frozen flagship budget **`flagship_e16_p32`**
(`exhaustiveness=16, mc_steps=0 auto/full, n_polish=32, thread_count=4,
grid_spacing=0.30, grid_margin=3.0, seed=7, mc_bfgs_iters=30,
polish_bfgs_iters=120`), where ILS dominates (~88% baseline wall share).
Flagship e16/p32 empirical run (`thread_count=4`, repeats=3 median, direct
native call wall): 10-case single-ligand set baseline `40924.53 ms`
(grid 1216.16 ms / 3.0%, ILS 38896.25 ms / 95.0%, polish 802.02 ms / 2.0%)
vs portable `38168.79 ms` (overall `1.072x`; ILS `1.063x`, polish `1.139x`,
grid `1.403x`) and AVX2 `32880.04 ms` (overall `1.245x`; ILS `1.239x`,
polish `1.226x`, grid `1.473x`). Same-receptor 20-ligand ESR1_ago batch
median: baseline `17680.11 ms` (grid 2179.84 ms / 12.3%, ILS 14797.09 ms /
83.7%, polish 682.51 ms / 3.9%) vs portable `15185.01 ms` (overall `1.164x`;
ILS `1.034x`, polish `1.116x`, grid-incl-cache `8.528x`) and AVX2
`12920.63 ms` (overall `1.368x`; ILS `1.224x`, polish `1.211x`,
grid-incl-cache `8.579x`). Top-1 success on the flagship 10-case diagnostic
cohort is `5/10` for all three variants (median RMSD 3.062 / 3.058 / 3.045 Å
for baseline / portable / AVX2), and exact f64 polish at f32-selected
flagship poses matches baseline native with `max |Δscore| = 0.0`. The older
`fast_screening_mc30` preserved results (grid-build ~70.2% baseline wall share)
remain `1.297x`/`1.386x` single-10-case and `5.207x`/`5.665x` batch for
portable/AVX2; fresh rerun confirms `1.299x`/`1.316x` and
`5.319x`/`5.399x`. All numbers are recorded as-is in the evidence JSON under
`summary.fast_screening_mc30` and `summary.flagship_e16_p32`.
Wave B's GPU break-even must be measured against the faster **Optimized-AVX2**
CPU reference at the **frozen flagship budget**, not only against the
grid-cache-dominated screening workload.

### 1.3 Why batch-primary and occupancy matter

A single-ligand `exhaustiveness=16` launch creates only 16 workgroups. On the
80-CU RX 6900 XT that uses at most 16/80 CUs = **20% CU occupancy**; even with
one workgroup per CU, most of the device sits idle and GDDR6 latency cannot be
hidden. Running 200 ligands as 200 separate single-ligand launches would launch
200 kernels and perform 200 device synchronizations (plus result copies and
launch latency per ligand). The primary `bg_hip_ils_search_batch` ABI fixes
both problems at once: `gridDim.x = num_ligands * exhaustiveness` schedules
16–64 ligands × 16 walkers = 256–1,024 workgroups in one launch (3.2–12.8
WG/CU), and a 200-ligand × 16-walker batch is 3,200 workgroups in **one
kernel launch and one host sync** (within the 4,096-workgroup batch cap; larger
products are split deterministically into waves, not 200 launches).

## 2. Scope and non-goals

### In scope

- `hip_grid_build`: receptor `f32` 3D affinity grid construction on device
  (`< 2 ms` target on gfx1030), plus f32 radial table, ligand atom-type
  palette channels, flat-cell Pauli-core grid, receptor metadata and the #5A
  `rec_flags` bitmap channels, all VRAM-resident.
- `bg_hip_ils_search_batch` (primary ABI): GPU-resident deterministic batch
  ILS search with `gridDim.x = num_ligands * exhaustiveness` and
  `1 Workgroup(64 threads) = 1 ILS Walker`: SplitMix64 RNG per walker,
  flattened-TorsionTree forward kinematics, MC mutation, BFGS minimization on
  6-DOF translation/rotation + torsion tangent coordinates with Armijo
  backtracking, local/global archive clustering, top-basin selection, zero
  host round-trips during search.
- Single-ligand `bg_hip_ils_search`: lightweight `num_ligands=1` wrapper over
  the batch ABI (for high-exhaustiveness `e >= 64` runs or diagnostics),
  honestly documenting the 20% occupancy at single-ligand `e=16`.
- Rust-CPU-once flattened TorsionTree SoA + ligand scorer SoA upload; no raw
  topology edge lists and no C++ duplicate `TorsionTree` builder.
- Optional final `f64` pairwise exact polish on CPU host (existing Rust
  `run_rust_ils_docking` Stage 3 code path), receiving only final basin states
  from GPU.
- C ABI versioned structs (ABI v3), fail-closed stubs, build/RPATH wiring,
  Python provider session API, doctor/feature probes, parity/determinism/speed
  benchmark harness.
- Memory layout and LDS budget enforcement; deterministic ordering; #5A
  metal/binding-water receptor flag channels.

### Explicit non-goals

- No score-only batch endpoint acceleration (superseded ADR-0001).
- No GPU exact `f64` pairwise scorer requirement; no `1e-12` grid parity claim.
- No automatic CPU fallback if HIP unavailable/error (fail-closed with typed
  error), no torch import in product runtime.
- No C++ reimplementation of the Rust `TorsionTree` builder; Rust CPU build is the
  single topology source.
- No raw ligand topology edge lists in the Wave B ABI (the flattened
  TorsionTree SoA replaces them).
- No claim promotion; all claim flags remain `False`.
- No neural rescoring / conformer generation / chemistry gate on GPU in Wave B.

## 3. Architecture: two kernels, batch-primary, zero host round-trips

### 3.1 Kernel ① `hip_grid_build` (< 2 ms target)

Inputs (host→device H2D once per receptor):
- Active receptor heavy atoms within grid bounding box + `r_cut`: SoA arrays
  `rec_coords_f32[N_rec][3]`, `rec_radii_f32`, `rec_vdw_f32`,
  `rec_flags_u8` (**#5A receptor flag bitmap**), plus
  `rec_type_id_u16`/type-indexed compact list.
- **Wave B #5A `rec_flags` receptor flag bitmap consensus** (`uint8_t`):

  | Bit | Mask | Symbol | Meaning |
  |---:|---:|---|---|
  | 0 | `0x01` | `BG_HIP_REC_FLAG_HYDROPHOBIC` | hydrophobic receptor heavy atom (`rec_heavy_hyd`) |
  | 1 | `0x02` | `BG_HIP_REC_FLAG_DONOR` | H-bond donor (`rec_heavy_donor`) |
  | 2 | `0x04` | `BG_HIP_REC_FLAG_ACCEPTOR` | H-bond acceptor (`rec_heavy_acceptor`) |
  | 3 | `0x08` | `BG_HIP_REC_FLAG_METAL` | metal-coordination atom (Zn/Mg/Fe/Ca channel) |
  | 4 | `0x10` | `BG_HIP_REC_FLAG_BINDING_WATER` | explicit binding-site water channel |
  | 5–7 | `0xE0` | reserved | must be zero in ABI v3 |

  Bits 0–2 preserve the existing consensus encoding; bits 3–4 are the Wave B
  #5A additions (metal-coordination and explicit binding-water channels). The
  same bitmap is used in `rec_flags` in `bg_hip_grid_params` and in the
  uploaded receptor-grid metadata; the grid builder routes metal and
  binding-water atoms into their dedicated channels/types rather than folding
  them silently into generic heavy atoms. Ligand atom-type flags in
  `lig_type_flags` remain bits 0–2 (`0x01` hyd, `0x02` donor, `0x04` acceptor).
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
  `lig_type_of_heavy` palette metadata, `precision=f32`), the #5A receptor flag
  metadata, and device pointers into a `bg_hip_receptor_grid` handle.
- **Target: < 2 ms** on RX 6900 XT for typical pocket grids (~60^3–120^3
  voxels, ~6–20 channels, ~1,500–6,000 active receptor atoms). Benchmark
  separately from first-call allocations (persistent workspace warm).

### 3.2 Kernel ② `bg_hip_ils_search_batch` — primary batch ABI (1 Workgroup = 64 threads = 1 ILS Walker)

**Primary launch mapping and occupancy (heterogeneous-safe):**
- Let `L = params->ligand->num_ligands`, `E_l = params->per_ligand_exhaustiveness[l]`
  (`1 <= E_l <= BG_HIP_ILS_MAX_WALKERS_PER_LIGAND = 256`), and
  `total_workgroups = sum_{l=0}^{L-1} E_l` (`= num_ligands * exhaustiveness`
  in the uniform-`E` special case). Launch `gridDim.x = total_workgroups`,
  `blockDim.x = 64` (one AMD wavefront) = one ILS Walker per workgroup;
  require `1 <= total_workgroups <= BG_HIP_ILS_MAX_BATCH_WORKGROUPS = 4096`.
  Example: 16 ligands × 16 walkers = 256 workgroups (3.2 WG/CU on 80 CUs);
  64 ligands × 16 walkers = 1,024 workgroups (12.8 WG/CU); 200 ligands × 16
  walkers = 3,200 workgroups in one launch and one host sync. Heterogeneous
  batches (e.g., `1gpk` with `n_rot=0 -> E_l=16, mc_steps_l=232` mixed with
  `1a30/3ag9/3bv9` with `n_rot>=6 -> E_l=24, mc_steps_l=800..1500` under the
  exact Rust `ils_search.rs` rule `mc_steps == 0 && exhaustiveness >= 12 && n_rot >= 6 -> exhaustiveness.max(24)`)
  run in **one launch** with exact CPU budget parity. If a larger request
  would exceed 4,096 workgroups (e.g. 200 ligands × 32 walkers = 6,400), the
  host splits it deterministically into waves of at most 4,096 workgroups
  (two launches), never into 200 per-ligand launches.
- Workgroup mapping: `wg = blockIdx.x`;
  `ligand_index = params->walker_ligand_id[wg]`;
  `walker_id = params->walker_local_id[wg]`;
  `mc_steps_l = params->per_ligand_mc_steps[ligand_index]`.
  O(1) table lookup per workgroup eliminates uniform-`E` divisibility
  assumptions and matches Rust CPU's heterogeneous auto-promotion verbatim.
  Each walker is deterministic from `master_seed` and `walker_id` using the
  exact Rust `worker_seed(master_seed, walker_id)` SplitMix64 mixing (no extra
  ligand-index mixing, so a ligand's walkers match the Rust CPU per-ligand
  stream), so results are invariant to CTA scheduling and wave count.
- Occupancy: 256–1,024 workgroups fill 80 CUs with 3.2–12.8 workgroups/CU;
  multi-wave batches sustain high occupancy. LDS per workgroup is ~8.6–16.3 KB
  (target ≤ 40 KB) allowing multiple resident workgroups per CU depending on
  register/LDS limits (register target ≤ 128 VGPR/thread). **Honest
  single-ligand limit:** `num_ligands=1` at `E=16` gives only 16 workgroups
  across 80 CUs = **20% CU occupancy**; the single-ligand wrapper is therefore
  reserved for high-exhaustiveness `E >= 64` (64+ workgroups) or diagnostics,
  not as the primary production path.
- Single-ligand wrapper: `bg_hip_ils_search(single_params, out_result, ...)`
  is a lightweight wrapper that validates `num_ligands == 1` and forwards to
  `bg_hip_ils_search_batch`; it uses the same batch structures and returns the
  same result buffer layout with `num_ligands=1`. There is no separate
  single-ligand kernel or duplicated algorithm.

**Flattened topology upload (Rust CPU once, no C++ duplicate):**
- Host Rust CPU builds `TorsionTree` once per ligand (existing
  `rust_engine_v2/src/torsion_tree.rs`) and flattens it into the
  `bg_hip_ils_ligand_soa_v1` VRAM arrays defined in §3.5: `node_parent`,
  `node_axis_atom_a`, `node_axis_atom_b`, `node_atom_offsets`,
  `node_atom_indices`, `node_dfs_order`, `heavy_coords_init`, `atom_to_node`,
  `num_rotatable_bonds`, plus batch `ligand_offsets` and companion offsets.
- No C++ `TorsionTree` builder exists: the GPU kernel consumes the flattened
  Rust tree arrays directly (uploaded once to VRAM; read-only and shared
  across all `E` walkers of the ligand, with the small per-ligand subset
  staged in LDS when beneficial). All indexing conventions (global flat
  atom/heavy/node/pair indices with per-ligand offset arrays) are stated in
  §3.5 and validated host-side before upload/call.

**Shared memory per workgroup (LDS ≤ 64 KB, target ≤ 40 KB):**
- ligand topology working copy (small compact subset of the flattened arrays
  for the current ligand; the full flattened SoA stays in VRAM/L2 and is
  shared across ligands/walkers);
- per-walker state: `TorsionState` (translation 3f + quaternion 4f +
  `torsions[n_rot]`), `RNG` state, `TorsionScratch` (coords `[n_atoms][3]`
  f32, forces/torques), tree node transforms (`r_nodes`, `o_nodes`, `u_axes`;
  ~n_nodes*[3x3+3+3] f32), gradient `[6+n_rot]`, candidate/next states;
- BFGS workspace: inverse Hessian `(6+n_rot)^2 f32` (for 16 rotors:
  22²×4 = 1.9 KB; for 32 rotors: 38²×4 = 5.8 KB), `s`, `y`, `hy`, `p`,
  `g`, `g_new` vectors (~0.6 KB), line-search scratch;
- archive: top `local_archive_cap=20` basin coordinates/states/energies are
  stored in per-ligand/per-walker VRAM slices by default; small ligands may
  keep the archive in LDS if the ~40 KB budget permits (large ligands 150
  atoms need ~38 KB archive alone, so archive stays in VRAM);
- grid lookup cache: full `f32` 3D grid is too large for full LDS residency
  (typical `60^3 × 8 types × 4 B = 6.9 MB`, `120^3 × 20 types × 4 B = 138 MB`),
  so the **full `f32` grid is VRAM-resident**; a workgroup may stage a sliding
  z/y tile or rely on L1/L2/Infinity-Cache for sparse trilinear corner reads.
  The contract is: grid is VRAM-resident; hot radial table + ligand-type
  metadata + any tile fit in LDS; no host memory access during search.

**Work per walker (exactly mirroring Rust `run_rust_ils_docking` Stage 2):**
- deterministic random initial state (or guided seeds when supplied for that
  ligand/walker);
- initial BFGS (`mc_bfgs_iters`, tolerance `1e-4`, line-search `8`);
- loop `step = 1..=mc_steps`: `mutate_state` (15% concerted move when
  `n_rot >= 6`, else translation/rotation/single-torsion mutation), BFGS
  optimize, Metropolis accept with `KB_T_KCAL=1.2`, archive promising local
  minima by heavy-atom RMSD (`cluster_rmsd=1.0 Å`, `local_archive_cap=20`);
- each energy/gradient evaluation:
  1. flattened-TorsionTree forward kinematics (heavy atoms fast path; same
     tree math/trig as Rust `torsion_tree.rs`, with f32 search geometry);
  2. `f32` 3D trilinear grid lookups per heavy atom driven by
     `lig_type_of_heavy` and `heavy_coords_init`/live coords, plus exact
     flat-cell Pauli-core add (`lig_heavy_vdw` gives vdW radii) and
     heavy-atom gradients;
  3. **CPU-precomputed `f32` `FastInternalTable`** (`INT_TABLE_DR=0.005 Å`,
     precomputing all 4 Rust `ils_search.rs` internal-pair attributes
     `r_sum = lig_heavy_radii[hi] + lig_heavy_radii[hk]`,
     `r_core = core_vdw_ratio * (lig_heavy_vdw[hi] + lig_heavy_vdw[hk])`,
     `is_hyd`, `is_hb` on CPU once into flat 1D `(E, dE/dr)` arrays
     `internal_table_e` / `internal_table_de_dr`) evaluated directly via
     `internal_pair_i/j/table_base`, exact heavy 1-4 Pauli core guard via
     `pair_14_i/j/r_core` (matching `ctx.internal_rep_heavy_only_pairs` with
     `w_core * (r_core - r)^2` for `r < r_core`), and zero-inside soft box wall;
  4. project Cartesian gradient to `(translation 3, rotation 3, torsions
     n_rot)` tangent space exactly like Rust `project_gradient_heavy`;
- BFGS update in `f32` (dense inverse Hessian, Armijo backtracking,
  steepest-descent retry, torsion wrap to `[-pi, pi)`).
- All 64 threads cooperate within one walker: parallelize energy/gradient over
  ligand heavy atoms (each lane takes a stride of heavy atoms for grid lookup +
  Pauli + internal/core/14 pairs), reduce energies/gradients via LDS/wavefront
  shuffle in fixed lane/atom order deterministically matching Rust f32
  accumulation as closely as possible; BFGS matrix ops striped across lanes;
  torsion FK tree traversal parallelized over atoms/nodes with fixed-order
  reduction. For small ligands (`n_heavy < 64`), inactive lanes mask out.
- Deterministic reduction order: fixed lane-strided partial sums reduced in
  fixed lane order; no atomics/float nondeterminism; repeated runs must be
  bit-identical on the same device/driver.
- Output (VRAM): per-ligand, per-walker archive entries + final selected
  basins/poses (`n_polish` per ligand) written into the batch result buffer.
  Host copies only the final small result buffer once after kernel completion
  (one sync per launch, not per ligand); optional Stage 3 exact `f64` pairwise
  BFGS polish runs on CPU per ligand and remains the authoritative total score.

### 3.3 Memory layout (VRAM and LDS) on RX 6900 XT (16 GB)

Let `nx,ny,nz` grid dims, `n_lt` ligand channels, `n_heavy` ligand heavy atoms,
`n_rec` active receptor atoms in grid box, `n_rot` rotors, `d = 6+n_rot`,
`L` batch ligands.

**VRAM (persistent grid session + batch ligand SoA + scratch):**

| Buffer | Shape / type | Typical (60³, 8 types, 1.5k rec, 16 ligands) | Large (120³, 20 types, 6k rec, 200 ligands) |
|---|---:|---:|---:|
| Smooth 3D grid (channel-major `[lt][z][y][x]`) | `n_lt * nx*ny*nz * f32` | 6.9 MB | 138.2 MB |
| Radial 1D table | `n_rec_types*n_lt*n_bins*f32` | ~0.6 MB | ~5 MB |
| Pauli grid CSR (offsets + atoms + coords + vdw) | `n_cells+1 u32 + n_rec*(u32+4*f32)` | ~0.02 MB | ~0.2 MB |
| Receptor metadata / headers / #5A rec flag channels | few KB + flag bitmap | < 1 MB | < 1 MB |
| Flattened ligand SoA (`bg_hip_ils_ligand_soa_v1`: TorsionTree + scorer arrays + pair tables) | concatenated per-ligand arrays; see §3.5 | < 0.1–0.5 MB | < 0.5–2 MB per ligand (~up to ~200 MB worst-case 200×large; typical 200 ligands < 50 MB) |
| Batch params / ligand_offsets / descriptors | `O(L)` | < 0.1 MB | < 0.5 MB |
| Per-walker VRAM archive (if archive not in LDS) | `L * E * 20 * (n_atoms*3 + state)*f32` | 16×16×20×~1.8 KB ≈ 9 MB | 200×16×20×~1.8 KB ≈ 115 MB |
| Batch output basin buffer (`n_polish` per ligand) | `L*n_polish*(coords+state)*f32` | 16×32×~1.8 KB ≈ 0.9 MB | 200×32×~1.8 KB ≈ 11.5 MB |
| **Persistent + batch total example** | | **~17 MB** | **~330–470 MB (<3% of 16 GB)** |

Even the largest grid uses < 1% of 16 GB VRAM; 16 GB leaves ample headroom even
for 200-ligand batches with per-walker archives. Grid is stored channel-major
`[lt][z][y][x]` (or `[z][y][x][lt]` for multi-type coalesced atomic
accumulation; choose layout via benchmark) and accessed with trilinear 8-corner
loads; `origin/dims/inv_spacing` stored in constant/`__constant__` or passed as
kernel args. Use `f32` grid (per ADR-0002 parity tier); optional `f64` grid only
if a future exactness study needs it and is not required for search.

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

Archive lives in VRAM for large ligands; small ligands may keep it in LDS to
avoid global traffic. LDS ~8–16 KB/workgroup allows multiple workgroups per CU
subject to register limits; register pressure target ≤ 128 VGPR/thread (RDNA2
has 256 VGPR/thread max, 1024 VGPR/wave); use templated/specialized kernels for
small vs large `n_rot`/`n_atoms` if needed.

**Batch occupancy / workgroup mapping math (E=16):**

| Batch ligands L | Workgroups `L*E` | WG/CU (80 CUs) | Host syncs | Note |
|---:|---:|---:|---:|---|
| 1 (single wrapper) | 16 | 0.2 (=16 CUs = **20% occupancy**) | 1 | not primary; use `e>=64` or diagnostics |
| 16 | 256 | 3.2 | 1 | hides GDDR6 latency |
| 64 | 1,024 | 12.8 | 1 | high occupancy |
| 200 | 3,200 | 40 | 1 | one launch, one sync (`<= 4096` cap) |
| 200 (E=32) | 6,400 | 80 | 2 waves | deterministic split `<= 4096` WG/wave |

### 3.4 Numerics and parity oracle

- GPU search path uses `f32` positions/energies/gradients for speed, matching
  the CPU Wave A `grid_precision="f32"` search mode; **exact `f64` pairwise
  polish stays on CPU** (`polish_bfgs_iters`) and remains the final score.
- **Parity oracle = Rust `f32` 3D-grid evaluator** (native `ReceptorAffinityGrid`
  with `grid_precision="f32"` + `GridPrecision::F32` internal table). Required
  checks:
  - Grid build parity: GPU `hip_grid_build` channels vs Rust f32 grid channels
    at sampled/all voxels: `max |ΔE| <= 1e-4` kcal/mol absolute (or documented
    f32 deterministic tolerance) and `max rel <= 1e-4`; `f32` arithmetic order
    difference may exceed binary exactness, so tolerance is explicit non-1e-12
    and documented. Receptor `rec_flags` bit 3/4 channels must be parity-checked
    against the #5A consensus encoding.
  - Energy/gradient parity at fixed poses: GPU batch kernel single-eval
    diagnostic vs Rust f32 grid evaluator (including flattened TorsionTree SoA
    and pair tables): `max |ΔE| <= 1e-3` kcal/mol and gradient finite-difference
    consistency; deterministic repeated runs bit-identical (or documented exact
    equality) per device. Batch result for `num_ligands=1` must equal the
    single-ligand wrapper result exactly.
  - Search quality non-regression: Top-1 exact-f64 score / RMSD distribution
    on documented cohort compared to CPU Wave A optimized f32 search at the
    frozen flagship budget; GPU must not degrade success rate or RMSD beyond
    pre-registered tolerance.
  - **Not** required: grid kernel matches exact pairwise `scorer_v2` to
    `<= 1e-12` (explicitly rejected as self-contradictory in ADR-0001 §11.2).
- Twist/flip/coordinate conventions must match Rust `torsion_tree.rs` exactly
  (quaternion multiplication `quat_exp(domega) * q`, translation update,
  torsion wrap `[-pi, pi)`), and mutation/seed logic must match Rust
  `ils_search.rs` for deterministic parity where possible.

### 3.5 C ABI sketch (ABI v3, C-compatible, batch-primary, fail-closed)

All structs start with `uint32_t struct_size; uint32_t abi_version;` reserved
zero fields; fixed-width types; no C++ ABI in public header; version script
exports only `bg_hip_*`; standalone stub returns typed unavailable errors on
CPU-only builds (no CPU fallback). All host arrays are contiguous and are
copied to VRAM once by the ABI layer; no host pointers are dereferenced on
device after upload.

```c
#define BG_HIP_ABI_VERSION 3u
#define BG_HIP_GRID_MAX_DIMS 512u
#define BG_HIP_ILS_MAX_WALKERS 256u              /* explicit global walker bound */
#define BG_HIP_ILS_MAX_WALKERS_PER_LIGAND 256u   /* per-ligand exhaustiveness cap (>=256) */
#define BG_HIP_ILS_MAX_BATCH_WORKGROUPS 4096u    /* gridDim.x cap per launch (>=4096) */
#define BG_HIP_ILS_MAX_BATCH_LIGANDS 256u
#define BG_HIP_ILS_MAX_ROTORS 64u
#define BG_HIP_ILS_MAX_ATOMS 256u
#define BG_HIP_ILS_MAX_NODES 256u
#define BG_HIP_ILS_MAX_INTERNAL_PAIRS 4096u
#define BG_HIP_ILS_MAX_PAIR_14 4096u

/* Wave B #5A receptor flag bitmap (bits 0..2 preserved; bits 3..4 added) */
#define BG_HIP_REC_FLAG_HYDROPHOBIC   0x01u /* bit 0 */
#define BG_HIP_REC_FLAG_DONOR         0x02u /* bit 1 */
#define BG_HIP_REC_FLAG_ACCEPTOR      0x04u /* bit 2 */
#define BG_HIP_REC_FLAG_METAL         0x08u /* bit 3: Zn/Mg/Fe/Ca metal-coordination */
#define BG_HIP_REC_FLAG_BINDING_WATER 0x10u /* bit 4: explicit binding-site water */
/* bits 5..7 reserved, must be 0 */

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
  const float* rec_coords;   /* [n_rec][3] f32, host pointer */
  const float* rec_radii;    /* [n_rec] f32 */
  const float* rec_vdw;      /* [n_rec] f32 */
  const uint8_t* rec_flags;  /* [n_rec] #5A bitmap: bit0 hyd, bit1 donor, bit2 acceptor, bit3 metal, bit4 binding_water */
  uint32_t n_rec;
  double origin[3];
  uint32_t dims[3];          /* [nx,ny,nz] */
  double spacing;
  double r_on, r_cut;
  double w_g1, w_g2, w_rep, w_hyd, w_hb;
  double soft_rep_scale, core_vdw_ratio, w_core;
  const float* lig_type_radii;   /* [n_lt] f32 */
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
```

**Flattened ligand/torsion SoA (uploaded directly from Rust CPU once):**

```c
/*
 * Batch indexing conventions (all indices are global flat indices into the
 * concatenated batch arrays unless explicitly noted):
 *   ligand l owns atoms      [ligand_offsets[l], ligand_offsets[l+1])
 *   ligand l owns heavy atoms [heavy_offsets[l], heavy_offsets[l+1])
 *   ligand l owns nodes       [node_offsets[l], node_offsets[l+1])
 *   ligand l owns internal pairs [internal_pair_offsets[l], internal_pair_offsets[l+1])
 *   ligand l owns 1-4 pairs   [pair_14_offsets[l], pair_14_offsets[l+1])
 * Every offset array has uint32_t length num_ligands + 1 with offsets[0]==0
 * and strictly non-decreasing values ending at the total array length.
 * local atom index = global atom index - ligand_offsets[l];
 * local node index = global node index - node_offsets[l].
 * heavy_coords_init is all-atom initial reference coordinates indexed by
 * global atom index; heavy_mask marks heavy atoms. The GPU derives the Rust
 * TorsionTree root_origin (heavy-atom centroid; all atoms if heavy_mask is
 * empty), ref_local = heavy_coords_init - root_origin, and gyration_radius =
 * max(1.0, sqrt(mean_heavy |ref_local|^2)) exactly as torsion_tree.rs builds
 * them. lig_heavy_vdw and
 * lig_type_of_heavy are indexed by global heavy-atom ordinal. node_parent is
 * the global node index of the parent, or UINT32_MAX for each ligand's root
 * node (node_offsets[l] is the root appended first in DFS preorder);
 * node_axis_atom_a/b and node_atom_indices store global atom indices;
 * node_atom_offsets has length total_nodes + 1 indexing node_atom_indices;
 * node_dfs_order lists global node indices in DFS preorder (each ligand's
 * segment is contiguous, root first); atom_to_node[global_atom] is the global
 * node index owning that atom; num_rotatable_bonds[l] is n_rot for ligand l
 * (torsion dimension d = 6 + num_rotatable_bonds[l]);
 * internal_pair_i/j are global atom indices (matching Rust FastIntPair.li/lk)
 * and internal_pair_table_base[p] is the global base bin offset into the
 * CPU-precomputed FastInternalTable 1D f32 arrays internal_table_e and
 * internal_table_de_dr (each of length total_internal_table_entries =
 * num_unique_pair_types * internal_table_n_bins), which already bake in all
 * 4 Rust ils_search.rs attributes: r_sum (X-ray radii sum), r_core (Pauli
 * core), is_hyd (hydrophobic), and is_hb (intramolecular H-bond);
 * pair_14_i/j are global atom indices and pair_14_r_core[p] is the exact
 * precomputed Pauli core cutoff r_core (matching Rust
 * ctx.internal_rep_heavy_only_pairs) evaluated with w_core from the grid.
 */
typedef struct {
  uint32_t struct_size;       /* sizeof(bg_hip_ils_ligand_soa_v1) */
  uint32_t abi_version;       /* BG_HIP_ABI_VERSION == 3 */
  uint32_t num_ligands;       /* L, 1..BG_HIP_ILS_MAX_BATCH_LIGANDS */
  uint32_t total_atoms;       /* ligand_offsets[L] */
  uint32_t total_heavy_atoms; /* heavy_offsets[L] */
  uint32_t total_nodes;       /* node_offsets[L] */
  uint32_t total_internal_pairs; /* internal_pair_offsets[L] */
  uint32_t total_internal_table_entries; /* num_unique_types * internal_table_n_bins */
  uint32_t internal_table_n_bins;        /* ceil(r_cut / INT_TABLE_DR) + 2; max_bin = n_bins - 2 */
  float    internal_table_inv_dr;        /* 1.0f / INT_TABLE_DR (200.0f for 0.005 A) */
  float    internal_table_r_cut_sq;      /* r_cut * r_cut */
  uint32_t total_pair_14;     /* pair_14_offsets[L] */

  /* Per-ligand offsets, all uint32_t [num_ligands+1] */
  const uint32_t* ligand_offsets;        /* atom offsets */
  const uint32_t* heavy_offsets;         /* heavy-atom ordinal offsets */
  const uint32_t* node_offsets;          /* TorsionTree node offsets */
  const uint32_t* internal_pair_offsets; /* internal_pair_* offsets */
  const uint32_t* pair_14_offsets;       /* pair_14_* offsets */

  /* Atom-indexed arrays, length total_atoms (global atom index) */
  const float*   heavy_coords_init;  /* [total_atoms][3] f32 initial reference coords */
  const uint8_t* heavy_mask;         /* [total_atoms] 1=heavy, 0=hydrogen */

  /* Heavy-atom-indexed arrays, length total_heavy_atoms (global heavy ordinal) */
  const float*    lig_heavy_vdw;     /* [total_heavy_atoms] f32 vdW radius (receptor-ligand Pauli Core) */
  const uint16_t* lig_type_of_heavy; /* [total_heavy_atoms] grid channel index into receptor grid */

  /* Flattened Rust TorsionTree SoA, length total_nodes unless noted */
  const uint32_t* node_parent;       /* [total_nodes] global parent node or UINT32_MAX root */
  const uint32_t* node_axis_atom_a;  /* [total_nodes] global atom index axis A */
  const uint32_t* node_axis_atom_b;  /* [total_nodes] global atom index axis B */
  const uint32_t* node_atom_offsets; /* [total_nodes+1] offsets into node_atom_indices */
  const uint32_t* node_atom_indices; /* [node_atom_offsets[total_nodes]] global atom indices */
  const uint32_t* node_dfs_order;    /* [total_nodes] global node indices in DFS preorder */
  const uint32_t* atom_to_node;      /* [total_atoms] global node index owning atom */
  const uint32_t* num_rotatable_bonds; /* [num_ligands] n_rot per ligand */

  /* CPU-precomputed flattened FastInternalTable (1:1 with Rust FastInternalTableValues::F32) */
  const uint32_t* internal_pair_i;          /* [total_internal_pairs] global atom i */
  const uint32_t* internal_pair_j;          /* [total_internal_pairs] global atom j */
  const uint32_t* internal_pair_table_base; /* [total_internal_pairs] base bin offset into internal_table_* */
  const float*    internal_table_e;         /* [total_internal_table_entries] f32 E(r) kcal/mol */
  const float*    internal_table_de_dr;     /* [total_internal_table_entries] f32 dE/dr kcal/(mol*A) */

  /* Exact heavy 1-4 pure-repulsive Pauli core guard (1:1 with ctx.internal_rep_heavy_only_pairs) */
  const uint32_t* pair_14_i;      /* [total_pair_14] global atom i */
  const uint32_t* pair_14_j;      /* [total_pair_14] global atom j */
  const float*    pair_14_r_core; /* [total_pair_14] f32 precomputed r_core cutoff (A) */
} bg_hip_ils_ligand_soa_v1;

typedef struct {
  uint32_t struct_size;  /* sizeof(bg_hip_ils_batch_params_v1) */
  uint32_t abi_version;  /* BG_HIP_ABI_VERSION == 3 */
  bg_hip_receptor_grid* grid;              /* built once per receptor, cached on host (carries w_core) */
  const bg_hip_ils_ligand_soa_v1* ligand;  /* flattened batch ligand SoA + FastInternalTable */
  const float* box_center;  /* [num_ligands][3] f32 per-ligand pocket box center */
  const float* box_half;    /* [num_ligands][3] f32 per-ligand pocket box half extents */
  uint64_t master_seed;
  /* Heterogeneous per-ligand walker & MC-step scheduling (1:1 with Rust auto-promotion):
   *   total_workgroups = sum_{l=0}^{L-1} per_ligand_exhaustiveness[l] <= 4096.
   *   In uniform-E batches this reduces to gridDim.x = num_ligands * exhaustiveness.
   *   Host resolves Rust ils_search.rs rules before launch:
   *     E_l = (req_mc_steps==0 && req_E>=12 && n_rot[l]>=6) ? max(req_E, 24) : req_E;
   *     mc_steps_l = req_mc_steps>0 ? req_mc_steps :
   *       n_rot<=2 ? clamp(160+25*n_rot+2*n_heavy,160,320) :
   *       n_rot<=5 ? clamp(220+50*n_rot+3*n_heavy,320,700) :
   *                  clamp(300+85*n_rot+4*n_heavy,800,1500). */
  uint32_t total_workgroups;               /* gridDim.x <= BG_HIP_ILS_MAX_BATCH_WORKGROUPS (4096) */
  const uint32_t* per_ligand_exhaustiveness; /* [num_ligands] E_l in [1, 256] */
  const uint32_t* per_ligand_mc_steps;       /* [num_ligands] resolved effective_mc_steps_l >= 1 */
  const uint32_t* walker_ligand_id;          /* [total_workgroups] O(1) wg -> ligand index l */
  const uint32_t* walker_local_id;           /* [total_workgroups] O(1) wg -> local walker id in [0, E_l) */
  uint32_t mc_bfgs_iters;   /* default 30 */
  uint32_t n_polish;        /* basins retained per ligand, default 32 */
  uint32_t cluster_rmsd_milli; /* 1.0 A in milli-Angstrom */
  uint32_t local_archive_cap;  /* default 20 */
  const float* guided_seeds;        /* [num_guided_seeds][7] f32 (tx,ty,tz,qw,qx,qy,qz) or NULL */
  const uint32_t* guided_seed_offsets; /* [num_ligands+1] optional, NULL when no seeds */
  uint32_t num_guided_seeds;
} bg_hip_ils_batch_params_v1;

typedef struct {
  uint32_t struct_size;  /* sizeof(bg_hip_ils_batch_result_v1) */
  uint32_t abi_version;  /* BG_HIP_ABI_VERSION == 3 */
  uint32_t num_ligands;
  uint32_t num_basins_total;             /* sum over ligands, <= L * n_polish */
  const uint32_t* ligand_basin_offsets;  /* [num_ligands+1] into basin arrays */
  const uint32_t* basin_atom_offsets;    /* [num_basins_total+1] into basin_coords (atoms) */
  const float* basin_coords;             /* [basin_atom_offsets[num_basins_total]][3] f32 */
  const float* basin_translation;        /* [num_basins_total][3] f32 */
  const float* basin_quaternion;         /* [num_basins_total][4] f32 */
  const uint32_t* basin_torsion_offsets; /* [num_basins_total+1] into basin_torsions */
  const float* basin_torsions;           /* [basin_torsion_offsets[num_basins_total]] f32 */
  const float* basin_grid_energy;        /* [num_basins_total] f32 */
  const uint32_t* basin_worker_id;       /* [num_basins_total] walker id within ligand */
  const uint32_t* basin_step_id;         /* [num_basins_total] */
  float kernel_ms;
} bg_hip_ils_batch_result_v1;

/* Primary Wave B ABI: gridDim.x = num_ligands * exhaustiveness (<= 4096 WG per launch). */
bg_hip_status bg_hip_ils_search_batch(
    const bg_hip_ils_batch_params_v1* params,
    bg_hip_ils_batch_result_v1** out_result,
    char* err_buf, size_t err_buf_len);

/* Lightweight num_ligands == 1 wrapper over bg_hip_ils_search_batch.
 * Reserved for high-exhaustiveness (e >= 64) runs or diagnostics; at e=16 it
 * uses only 16/80 CUs = 20% occupancy. Requires params->ligand->num_ligands == 1. */
bg_hip_status bg_hip_ils_search(
    const bg_hip_ils_batch_params_v1* single_params,
    bg_hip_ils_batch_result_v1** out_result,
    char* err_buf, size_t err_buf_len);

void bg_hip_ils_batch_result_destroy(bg_hip_ils_batch_result_v1* result);
```

- `hip_grid_build` returns grid handle owned by host session; multiple ligand
  batches reuse the same grid handle (amortizes <2 ms build across
  multi-ligand batch / repeated searches).
- `bg_hip_ils_search_batch` performs one kernel launch (or a deterministic
  small wave split when `L*E > 4096`), synchronizes once, copies back the final
  basin result buffer once; no host callbacks/round-trips during MC/BFGS.
- `bg_hip_ils_search` is only a `num_ligands=1` wrapper that forwards to the
  batch entry point and returns the same result layout with `num_ligands=1`;
  there is no separate single-ligand algorithm/kernel.
- Error paths fail closed (`BG_HIP_ERR_UNAVAILABLE` if no qualified ROCm
  device / stub build; no CPU fallback). Validate all pointers/lengths/limits
  before device work: `num_ligands` in `[1,256]`, every
  `per_ligand_exhaustiveness[l]` in `[1,256]`, every
  `per_ligand_mc_steps[l] >= 1`, `total_workgroups == sum_l E_l` in
  `[1, 4096]` per launch (or deterministic wave split), `walker_ligand_id` /
  `walker_local_id` bijectively covering all `(l, w)` pairs,
  `num_rotatable_bonds[l] <= 64`, atom count `<= 256` per ligand, node count
  `<= 256` per ligand, pair counts `<= 4096` per ligand,
  `internal_pair_table_base[p] + internal_table_n_bins <= total_internal_table_entries`,
  all offset arrays non-decreasing/in-bounds, #5A `rec_flags` reserved bits
  5–7 zero, NaN/Inf rejected, oversize input rejected.

### 3.6 Python provider and product integration

- `betelgeuze_engine_v2/docking/hip_ils_provider.py` (new, lazy-imported,
  zero-torch): `HipReceptorGridSession`, `hip_ils_search_batch(...)` primary,
  `hip_ils_search(...)` single-ligand wrapper, flattened Rust-TorsionTree SoA
  upload helpers, parity/self-test helpers; returns explicit `unavailable`
  typed error on CPU-only.
- Doctor/feature probe: new `hip_ils_batch` / `hip_ils` status default-off,
  fail-closed, with `backend_id`/ROCm/gfx1030 metadata and batch/occupancy
  capability fields (`max_batch_workgroups=4096`, `max_walkers_per_ligand=256`);
  existing `rust_native_cpu`/`hip_batch` status untouched.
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
repeats `R>=5` (Wave B GPU runs may use `R>=3` with justification), report
median [min, max]; never invert speedup:
`speedup = baseline_ms / optimized_ms`, `cpu_over_gpu = cpu_ms / gpu_ms`,
`gpu_over_cpu = gpu_ms / cpu_ms`; label clearly.

Measure separately:
- `t_grid_build_ms`: host `hip_grid_build` call wall time including H2D input
  and kernel (target `< 2 ms`); warm device/workspace.
- `t_grid_reuse_ms`: per-batch descriptor update + launch overhead (expected
  µs–0.2 ms); grid handle reused across all `L` ligands.
- `t_search_gpu_ms`: batch kernel wall time including launch + one D2H result
  copy (`L*E` workgroups, one sync for `L*E <= 4096`); `t_kernel_only_ms` via
  HIP events.
- `t_polish_cpu_ms`: exact `f64` Stage 3 polish on final basins (host, per
  ligand; can be parallelized on CPU host threads=4).
- `t_e2e_gpu_ms = t_grid_build / B_ligands + t_search_gpu_batch + t_polish_cpu_batch`;
  `t_e2e_cpu_ms = baseline/optimized CPU run_rust_ils_docking` at the same
  frozen flagship budget (`exhaustiveness=16, mc_steps=0 auto/full,
  n_polish=32, thread_count=4`, grid spacing/precision f32 where CPU optimized
  comparison applies, same seed). Also report screening
  (`fast_screening_mc30`) separately but never attribute its cache-dominated
  speedup to flagship search.

### 4.2 Break-even model and occupancy requirements

GPU wins E2E only when:
`t_grid_build / B_ligands + t_search_gpu_batch + t_polish_cpu_batch < t_search_cpu + t_polish_cpu`
where `B_ligands` is same-receptor batch reuse count. Because CPU AVX2 Wave A
optimized search is fast at flagship budget (ILS ~88% share), expected
break-even is at larger `exhaustiveness` (>=16–32), high rotor counts
(`n_rot >= 6`), multiple ligands sharing one receptor grid, or repeated
reseeding runs; small ligands/exhaustiveness may remain CPU-faster. **GPU
benchmark must use batch occupancy**: single-ligand `e=16` fills only 20% of
80 CUs (16 workgroups), so a single-ligand-only benchmark understates the
batch design. Plan sweep:
- Primary batch sweep: 16–64 ligands sharing one receptor grid × `e=16` =
  256–1,024 workgroups (3.2–12.8 WG/CU), one launch/one sync; measure
  `t_grid_build` once, `t_search_gpu_batch`, and E2E vs CPU AVX2 flagship.
- 200-ligand scenario: 200 × 16 = 3,200 workgroups in one launch/one sync
  (`<=4096` cap); compare with 200 single-ligand launches (which would incur
  200 syncs and 20% occupancy) and report honest gain from batching.
- High-exhaustiveness single-ligand sweep: `e ∈ {4, 8, 16, 64, 128, 256}` on
  documented CASF/unseen cohort, explicitly reporting the 20% occupancy at
  `e=16`, 64/80=80% at `e=64`, and saturation at `e>=80`.
- Wave split test: `200 × 32 = 6,400 > 4096` splits into two deterministic
  waves; verify bit-identical results and one host sync per wave.
- Parity gates (before timing claims): grid parity (Rust f32 grid vs GPU),
  #5A `rec_flags` metal/water channel parity, flattened TorsionTree SoA
  parity, fixed-pose eval parity, batch `num_ligands=1` equals single wrapper,
  top-1 exact-f64 score/RMSD non-regression on cohort; report failed gates; do
  not claim speedup if parity fails.
- Stop/go: proceed to Wave C production integration only if GPU E2E beats
  Optimized-AVX2 CPU at the frozen flagship budget by a pre-registered margin
  on at least one documented batch regime (e.g. >=1.5x on high-rotor
  multi-ligand batch, or >=1.2x on 10-case single set) with non-regressed
  Top-1/RMSD; otherwise keep CPU default and report honest no-gain (like
  ADR-0001 did).

### 4.3 Required evidence artifacts (Wave B)

- `benchmarks/docking_search_v2/evidence/step9_waveB_hip_ils_rocm.json` (exact
  path to be coordinated with other Wave B workers; do not overwrite w1/w2/w4
  files): hardware/ROCm/device libs SHA-256, build commands, grid build ms,
  batch/kernel ms, workgroup/L occupancy metrics, E2E speedups (baseline CPU /
  AVX2 CPU / GPU), Top-1/RMSD cohort sample sizes, parity max ΔE/Δgrad vs Rust
  f32 oracle, exact CPU polish parity (`max |Δscore|` vs baseline native on
  same GPU-selected coords if applicable), VRAM/LDS usage, #5A flag channel
  parity, flattened TorsionTree SoA parity, limitations, all claim flags
  `false`.
- Unit/integration tests: C ABI validation/fail-closed stub tests on CPU-only
  (must pass without ROCm), provider fail-closed/zero-torch tests, constants
  checks (`MAX_WALKERS>=256`, `MAX_WALKERS_PER_LIGAND>=256`,
  `MAX_BATCH_WORKGROUPS>=4096`), batch wrapper `num_ligands=1` equivalence,
  #5A rec_flags bit3/bit4 tests, GPU tests skip/fail-closed when device absent,
  parity tests on device.

## 5. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Single-ligand `e=16` low occupancy (20% CUs) | GPU underutilized / misleading benchmark | batch-primary `gridDim.x = L*E`; require 16–64+ ligand batches for occupancy; single wrapper only for e>=64/diagnostics; report occupancy |
| Batch launch exceeds workgroup cap | launch failure / nondeterministic split | hard cap `MAX_BATCH_WORKGROUPS=4096`; deterministic waves; reject invalid `L*E` or split with bit-identical results |
| GPU search slower than AVX2 CPU at flagship budget | no adoption / false claims | frozen flagship e16/p32 break-even sweep; honest reporting; keep CPU default; opt-in only |
| LDS overflow / low occupancy for large ligands | spills to local memory, slow | templated kernels per `n_rot`/`n_atoms`; archive in VRAM; explicit LDS budget tests/static sizes |
| Flattened TorsionTree SoA indexing drift vs Rust CPU | wrong kinematics / parity failure | Rust CPU is single source; host-side offset/index validation; ABI schema tests; no C++ duplicate build; fixed reduction order |
| #5A `rec_flags` mismatch (metal/water bits) | wrong chemistry channel / parity failure | explicit bit-map table in ADR/header; reserved bits must be zero; GPU vs Rust grid channel parity tests on synthetic metal/water receptors |
| f32 accumulation differences vs Rust f32 oracle | parity drift | fixed lane-order reduction, no atomics; define explicit f32 tolerance (not 1e-12); deterministic repeat tests |
| ROCm 6.0.2/gfx1030 portability/loader issues | unavailable/wrong device | reuse Step 7 gating/RUNPATH patterns (no LD_LIBRARY_PATH), explicit device/lib checks, fail-closed stub |
| Zero host round-trips violated by lazy debug/validation | stalls | validate all args/offsets on host before upload/launch; no host callbacks/device malloc in inner loop; event/wall timing audit |
| Scope creep/claim inflation | scientific risk | ADR-0002 parity tier explicit; exact f64 polish CPU; claim flags false; zero-torch tests |
| Grid build > 2 ms on large receptors | setup dominates | benchmark <2 ms target on documented pocket grids; report per-case build time and amortization; if >2 ms document honestly |

## 6. Alternatives considered

1. **ADR-0001 persistent score-only grid batch** — superseded (0% E2E on 10k
   score-only batch; grid vs 1e-12 self-contradiction).
2. **Single-ligand `bg_hip_ils_search` as primary ABI** — rejected as primary:
   at `e=16` it launches only 16 workgroups = 20% CU occupancy on 80 CUs, and
   a 200-ligand workload would require 200 kernel launches and 200 host
   syncs. Kept only as a lightweight `num_ligands=1` wrapper for `e>=64` or
   diagnostics.
3. **C++ duplicate `TorsionTree` builder on host/device** — rejected: two
   topology builders can drift from Rust `torsion_tree.rs`, duplicate validation
   and maintenance, and risk parity errors. Single source is Rust CPU built
   once, flattened to SoA and uploaded directly to VRAM.
4. **GPU exact f64 pairwise ScorerV2 polish** — would satisfy 1e-12 directly
   but poor GPU utilization/low arithmetic intensity and loses CPU AVX2
   optimized exact polish; keep exact polish on CPU. Rejected for Wave B.
5. **GPU only MC (coarse poses) then full CPU BFGS** — avoids GPU BFGS but
   keeps CPU search bottleneck and host transfers; rejected because Wave B
   target is zero host round-trips during MC+BFGS.
6. **CUDA/other vendor implementation** — target host is RX 6900 XT/gfx1030
   ROCm 6.0.2; rejected for Wave B.

## 7. Decision and acceptance criteria

**Decision:** adopt **batch-primary** GPU-resident ILS
(`hip_grid_build` < 2 ms + `bg_hip_ils_search_batch` with
`gridDim.x = num_ligands * exhaustiveness` building 256–1,024 workgroups for
16–64 ligands × 16 walkers and 3,200 workgroups for 200 ligands × 16 walkers
in one launch/one host sync; `1 Workgroup(64 threads)=1 ILS Walker`; f32 3D
grid in VRAM/LDS; zero host round-trips; flattened Rust-CPU-once TorsionTree
SoA upload; required ligand scorer arrays; #5A receptor flags incl metal and
binding-water channels; single-ligand `bg_hip_ils_search` as `num_ligands=1`
wrapper only; parity oracle = Rust f32 3D grid evaluator; CPU exact f64 final
polish) as Wave B ROCm architecture, superseding ADR-0001.

Acceptance criteria:
1. `hip_grid_build` verified on gfx1030 with measured build time reported
   (target < 2 ms on documented pocket grids) and grid parity vs Rust f32 grid
   oracle within documented tolerance, including #5A `rec_flags` bit3
   metal/binding-water bit4 channel parity.
2. `bg_hip_ils_search_batch` is the primary entry point: `gridDim.x =
   num_ligands * exhaustiveness` verified with 16–64 ligand batches
   (256–1,024 WG, 3.2–12.8 WG/CU) and 200-ligand one-launch/one-sync scenario
   (3,200 WG <= 4096), deterministic wave split above cap; zero host
   round-trips during MC/BFGS; deterministic repeated runs; ABI constants
   `MAX_WALKERS>=256`, `MAX_WALKERS_PER_LIGAND>=256`,
   `MAX_BATCH_WORKGROUPS>=4096` present; C ABI fail-closed stub tests pass on
   CPU-only; zero-torch provider tests pass. Single-ligand `bg_hip_ils_search`
   wrapper returns identical results to batch with `num_ligands=1` and its
   20% occupancy at `e=16` is documented.
3. Flattened TorsionTree SoA arrays (`node_parent`, `node_axis_atom_a`,
   `node_axis_atom_b`, `node_atom_offsets`, `node_atom_indices`,
   `node_dfs_order`, `heavy_coords_init`, `atom_to_node`,
   `num_rotatable_bonds`, batch `ligand_offsets` and companion offsets),
   required receptor-interaction arrays (`lig_heavy_vdw`, `lig_type_of_heavy`),
   CPU-precomputed flattened `FastInternalTable` (`internal_pair_i`,
   `internal_pair_j`, `internal_pair_table_base`, `internal_table_e`,
   `internal_table_de_dr`, `internal_table_n_bins`, `internal_table_inv_dr`,
   `internal_table_r_cut_sq`), exact heavy 1-4 Pauli core guard
   (`pair_14_i`, `pair_14_j`, `pair_14_r_core`), and heterogeneous batch
   scheduling arrays (`total_workgroups`, `per_ligand_exhaustiveness`,
   `per_ligand_mc_steps`, `walker_ligand_id`, `walker_local_id`) are validated
   in ABI tests; no raw topology edge lists are accepted; no C++
   `TorsionTree builder` duplicate or GPU internal-table recomputation exists.
4. Top-1 success rate / RMSD non-regression vs CPU Wave A optimized f32 search
   at the frozen flagship budget on documented cohort (exact f64 final polish
   intact, `max |Δscore| <= 1e-12` for exact polish vs baseline native where
   coords identical).
5. Break-even benchmark evidence committed with honest `speedup =
   baseline_ms/optimized_ms` (never inverted), CPU AVX2 flagship and
   screening-labeled references, occupancy/workgroup counts, cohort sizes,
   hardware/ROCm hashes, limitations, claim flags `false`.
6. Opt-in default-off integration; existing Rust/Python API defaults preserved;
   no modifications to frozen baseline native module; no torch.

## 8. Wave B implementation checklist

- [ ] Add `bg_hip_ils_ligand_soa_v1`, `bg_hip_ils_batch_params_v1`,
      `bg_hip_ils_batch_result_v1` v3 types/constants and #5A rec flag
      bitmap/table to provider header; static ABI size/alignment asserts.
- [ ] Add fail-closed stub symbols (`bg_hip_ils_search_batch`,
      `bg_hip_ils_search` wrapper, grid build/destroy, result destroy);
      verify symbol isolation/version script policy.
- [ ] Implement session create/destroy/metadata + receptor upload + 3D grid
      build/upload including #5A metal/binding-water flag channels.
- [ ] Implement Rust-side flat TorsionTree/ligand SoA packer/upload helper
      (single source in Rust; no C++ tree builder).
- [ ] Implement batch kernel `bg_hip_ils_search_batch` with
      `gridDim.x = num_ligands * exhaustiveness`, one WG/walker, LDS workspace,
      VRAM archive/output, deterministic reductions, and `num_ligands=1`
      wrapper.
- [ ] Implement test harness: 16–64 ligand batch occupancy, 200-ligand
      one-launch/one-sync, >4096 deterministic wave split, single wrapper
      equivalence, #5A rec_flags channel parity, TorsionTree SoA parity,
      f32 Rust oracle parity/tolerance.
- [ ] Add C ABI unit tests, fixture parity/determinism tests, OOM/LDS tests,
      CPU-only fail-closed/zero-torch tests.
- [ ] Extend Python `HipReceptorGridSession` batch API, doctor/feature probes
      (default off, explicit library path only), API option scope docs/tests.
- [ ] Extend benchmark harness/report for batch/flagship CPU references and
      occupancy/break-even; enforce arithmetic invariants/no false speedup.
- [ ] Rebuild clean `/tmp`-free verification workflow, verify RUNPATH/ldd with
      `env -u LD_LIBRARY_PATH`, run provider/API/HIP tests and docs tests.
- [ ] Commit evidence report + ADR eligibility review; keep claim flags false
      and sealed tables unchanged.

## 9. References

- `benchmarks/docking_search_v2/evidence/step9_waveA_cpu_kernel_speedup.json` —
  Wave A CPU kernel parity/f32/AVX2 evidence, labelled `fast_screening_mc30`
  vs `flagship_e16_p32` phase-decomposed speed evidence, wheel hashes/build
  info, claim flags false.
- `benchmarks/docking_search_v2/wave9_cpu_kernel_bench.py` — Wave A Turn 2
  reproducible CPU benchmark + evidence merge script.
- `docs/adr/ADR-0001-persistent-receptor-grid-gpu-batch.md` — superseded
  score-only persistent receptor-grid batch (0% score-only 10k E2E speedup;
  grid vs `1e-12` pairwise self-contradiction rationale).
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

---

*ADR-0002 is a design proposal for Wave B; Phase 1 evidence and Wave A CPU
benchmarks remain the qualified state. No scientific or affinity claim is
asserted; all claim flags remain `False`.*


## 10. Wave B implementation status (as-built notes)

The Wave B native provider (`native/src/hip/hip_ils_provider.{h,hip}`,
stub `hip_ils_provider_stub.cpp`) and Python provider
(`betelgeuze_engine_v2/docking/hip_ils_provider.py`) implement the v3 ABI
with these as-built details and documented deviations from the design text:

- **Search kernel**: one workgroup (64 threads) per walker; cooperative
  f32 geometry/FK/projection, f32 BFGS inverse-Hessian/vectors in LDS,
  f32 linear FastInternalTable F32 evaluation (matching
  `rust_engine_v2/src/ils_search.rs` verbatim), f32 3D trilinear grid,
  f32 flat-cell Pauli core, deterministic SplitMix64 RNG and fixed-order
  lane reductions.  Workgroups are split deterministically into waves of
  <=4096 `gridDim.x` when needed.
- **Fixed-pose diagnostic kernel**: keeps f64 geometry/FK/projection and
  reconstructs internal energies/gradients with C1 cubic Hermite from the
  same f32 `(E, dE/dr)` table values; this is used only by the diagnostic
  `bg_hip_ils_eval_fixed_pose` parity path (Rust f32 grid evaluator
  tolerance <=1e-3 kcal/mol) and does not change the search objective.
- **Grid build**: GPU radial-table kernel + f32 smooth 3D grid fill/cap
  kernels; the Pauli CSR flat-cell grid is constructed once on the host
  from receptor typing and uploaded to VRAM.  Single-case warm grid build
  is ~10 ms (not the <2 ms design target); see the Wave B evidence report
  for measured timings and limitations.
- **Polish**: selected basins are polished on CPU via the authoritative
  exact f64 rust-native ScorerV2 BFGS (zero torch).  The provider requests
  up to `candidate_n_polish = min(256, max(n_polish, min(64,
  2*n_polish)))` distinct basins from GPU merge, performs a cheap exact
  single-point ScorerV2 total_score pre-screen, selects the top `n_polish`
  deterministically, and polishes exactly those `n_polish` basins; returned
  pose count is <= `n_polish`.  This prescreen time is included in exact
  polish timing.
- **#5A flags**: `rec_flags` bits 0..3 (hyd/donor/acceptor/metal) follow the
  existing Rust grid semantics; bit4 (`binding_water`) is uploaded,
  round-tripped, and preserved as metadata with default-off physics (no
  Rust water oracle exists on this branch).  `metal_coordination` and
  `keep_binding_waters` keywords are accepted compatibly; `w_elec != 0`,
  directional hbond, and `w_box != 1.0` fail closed with ValueError.
- **Evidence**: `benchmarks/docking_search_v2/evidence/
  step9_waveB_gpu_ils_rocm_report.{json,md}` records parity, CASF-85 30-case
  accuracy/PoseBusters, speed matrix, VRAM, hashes and all limitations with
  all claim flags `False`.
