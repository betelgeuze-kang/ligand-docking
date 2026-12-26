# Changelog

This changelog tracks the independent `betelgeuze-engine-v2` distribution. The
legacy/product monorepo has separate operational evidence and does not inherit a
scientific claim from a package version.

## v0.13.0-beta — Step10 Wave 10C Phase A (checkpoint v2, API recovery, data qualification, ROCm matrix, docs)

- **Phase A only (`CONDITIONAL_GO / PHASE_A_ONLY`):** no R4.1 training/weight
  edits, no sealed evaluation (`Sealed-R4-Drug`/`Sealed-R5`), no long 5k/10k
  GPU stress, no frozen physics changes, no claim promotion, no push/tag/PR;
  `VS_STREAM_MAX_LIGANDS = 5000` unchanged; all claim flags False.
- **Checkpoint v2 (`betelgeuze.vs_streaming_checkpoint/2.0.0`):** header
  binds receptor/ligand-manifest/pocket/engine-build/R4-weights/feature-schema
  hashes + `store_top_pose_coords` + signature; fail-closed error codes
  (`checkpoint_version_mismatch`, `checkpoint_signature_mismatch`,
  `checkpoint_corrupted`, `checkpoint_duplicate_batch`); legacy v1 rejected;
  only incomplete trailing line recovered; per-batch `result_sha256` and
  top-pose coords verified. 7 mandatory negative scenarios + legacy/helper
  tests pass. Streamer adds optional top-pose coords, direct Zero-Torch native
  `score_r4_pose_vs_batch` path, `async_overlap` auto-disable for batch<128;
  bounded GPU check passed under `flock`.
- **API/Recovery (G2):** 5,001 ligands rejected HTTP 422/0 jobs; 5,000 boundary
  accepted (no long GPU); checkpoint v2/.raw sidecar integrity integrated;
  **R1/R2/R3/R5/R6 PASS** (same-process, subprocess SIGKILL, full uvicorn
  restart + durable `vs_hits.csv`/`enrichment_ready.json`, checkpoint-vs-.raw
  mismatch, SQLite-vs-disk mismatch); SQLite integrity ok/WAL [0,0,0]/0 stale
  running; **R4 long GPU streaming + 5,000/5,000×2 stress = NOT_RUN (Phase B)**.
- **Native/ROCm:** cargo 37 passed; base Rust diff 0; default-off
  `1gpk/1h23/3ag9` max|Δ|=0.0; R4 real parity `8.88e-16`/`3.55e-15`; metal v2
  wall FD `4.75e-10`; actual RX 6900 XT probe `warpSize=32` + all 6 kernels
  wavefront 32 (not assumed 64), 40 CUs, 15.98 GiB, ROCm 6.0.2;
  `docs/ROCM_SUPPORT_MATRIX.md` added.
- **Data qualification (w1; read-only):** **G4 = BLOCKED** (no commercial-clean
  non-CASF experimental affinity dataset locally; surrogate `-e_v040` fallback
  prohibited); assay Kd/Ki unknown 285/2,675,657; zero-leakage ID intersections
  all 0 vs R3.5 training; split policy concrete; **G6 independent
  generalization = BLOCKED/NOT_RUN** (Sealed-R4-Drug reclassified
  `historical_holdout_reassessment`; no Sealed-R5/untouched locked cohort);
  Phase B 4-axis Pose/Affinity/VS criteria formalized.
- **CI baseline & G5 remediation (PASS):** resolved both PR #651
  `complete-engine-v2-suite` residual failures by restoring the exact 2 frozen
  PR484 predecessor/successor leaf workflow files from `cabe01deb` (47 other
  retired workflows and all 9 required workflows untouched) and restoring the
  PR #303 eager native preload in `betelgeuze_engine_v2/__init__.py` (optional
  absent wheel tolerated, installed `OSError` fatal on first import, Zero-Torch
  preserved). Hardened readiness probes so installed native `OSError` fails
  closed in `betelgeuze doctor --json` (`healthy=False`, exit 1) and
  `/api/v1/health` (HTTP 503 `status="degraded"`, `ready=False`,
  `executor_available=False`), and consolidated Checkpoint v2 helpers in
  `betelgeuze_app/docking_pipeline.py` onto `vs_batch_streamer.py` as single
  source of truth. Wave10B 15 CI actions remain separated (2 active fixes, 9
  jobs/5 workflows retired, 4 jobs/3 hybrid PR-trust workflows).
- **Docs/supply chain:** `docs/QUICKSTART.md`, `docs/OPERATIONS_RUNBOOK.md`,
  `docs/ROCM_SUPPORT_MATRIX.md`; `scripts/audit_supply_chain.sh` produces 5
  separated artifacts (SBOM, license, vulnerability `NOT_RUN` no scanner/
  offline, secrets, provenance) distinguishing local env vs Docker image.
- **Boundary:** existing sealed tables unchanged; Phase A stop; no push.

## v0.12.0-beta — Step10 Wave 10B (R4-PoseVS, metal v2, Flex PB fix, archive, speed/streaming, CI)

- **R4-PoseVS opt-in dual head (default r35 unchanged):** pure-NumPy Zero-Torch
  runtime + JSON schema `betelgeuze.rescorer_r4_pose_vs/1.0.0` (35D features,
  3-member pose + 3-member VS/affinity ensemble, per-member
  `pkd_scale`/`pkd_bias`, clash guard `[0.75,0.80]` wall). Exposes
  `pose_score`, `predicted_pKd`, `vs_rank_score`, `confidence_tier`,
  `applicability_warning` in JSON/CSV/SDF tags/OpenAPI/CLI/API single+batch;
  fail-closed HTTP 400 `rescorer_unavailable` on missing weights. Real R4
  pipeline/CLI/API/batch E2E passed (actual weights, Zero-Torch).
  Training strictly on `step4_r3` train split (3,713 cases/107,683 poses) +
  surrogate VS target; Sealed-R4/R5 never accessed; CASF-2016/LIT-PCBA
  excluded from training.
  - CASF-2016 scoring/ranking N=283/285: r/RMSE B0 `0.5059/1.8747`, R3.5
    `0.5708/1.7845`, **R4 `0.5712/1.7838`**, smina `0.5293/1.8439`; rank
    median Spearman 0.700 (59 groups).
  - Pose gate local fast diagnostic: CASF-85 R4 `36/82` vs `34/82`; Source C
    `23/87` vs `17/87`; Sealed-R3 nonC `48/93` vs `47/93`; Drug partial-175
    R4 `84/175 (48.0%)` vs `81/175` — **>63.6% target NOT met**; PB top1
    100% on 262 ok; PB-120/PB-Unseen 220/398 unscored gap; val top1 38.55%
    vs 38.36% (flat).
  - LIT-PCBA `ESR1_ant` full uncapped 4,980 (100/4,880, 4,979 scored):
    R4_VS EF1 `2.988`, EF5 `1.400`, BEDROC `0.048`, ROC `0.609`, PR `0.030`;
    paired smina N=200 prevalence .50 EF1 `2.000`, EF5 `1.600`, BEDROC
    `0.877` vs R4_VS `2.000/1.200/0.786`; core-5 bounded subsets; 9 other
    targets decoys unscored gap. Rust native parity real JSON max |Δ| 
    `8.88e-16/3.55e-15`, tier/warning exact.
- **Persistent archive/N25 diagnosis:** CASF-2016 285/285 receptors fetched
  (136 MB); LIT-PCBA 10 targets materialized (0.180 GiB, <3 GiB cap, disk
  >=25 GiB). N25: e4/p8 R3.5 11/25, e16/p32 14/25 vs smina 20/25; e16 7
  search-pool + 4 ranking failures; dominant search/planner pool deficit.
- **metal_coordination v2:** capped C1 window 1.95–2.45 Å/decay 2.80 Å/inner
  wall 1.75 Å, directional donor geometry, per-metal −2.0/complex −3.0 caps;
  default-off bit-exact `0.0`. N31 paired A/B: Top-1 9→8/31, Top-5 16→19,
  PB 24→23 & all-pose 116/155 both, **3 PB regressions (gate FAIL)**; term
  sum bounded -42.294 vs -162.36; keep opt-in experimental default off.
- **Flex-in-ILS PB fix:** root cause missing ligand heavy internal repulsion
  (1-4 pair 2.414 Å <0.75 vdw-sum 2.55); `FlexChemGuard` + adaptive MMFF
  cleanup. 10 severe cases: **PB 10/10 top-1 & 50/50 poses achieved**,
  geometry bond `1.71e-14 Å`/angle `1.42e-12°`/chirality `8.88e-16 Å³`,
  Top-1 `0/10`, RMSD med `6.818` vs rigid `7.516`/wrapper `7.573`, wall
  ~1.7 s. N=15 cohort: rigid Top1 2/15, Top3 3/15, RMSD med `4.573`, PB
  15/15 & 75/75, 1.82 s; Flex Top1 2/15, Top3 5/15, RMSD `5.572`, PB
  15/15 top1 & 70/75 poses, 1.02 s (honest no Top1 gain/median worse).
  Default off bit-exact 0.0.
- **ScorerV2/async overlap/speed:** `ScorerV2` opt default-off 0.0 diff;
  async overlap bit-identical to sequential but slower (chunk25 GPU
  underutilization). Clean reconstructed matrix: flagship N50
  `34,083→5,733 ms` **5.94×**, N200 `117,949→18,422 ms` **6.40×**; fast N50
  `7,520→3,632 ms` **2.07×**, N200 `25,351→5,830 ms` **4.35×**; async
  4.16/4.35/1.13/1.10×; N200 phases grid 11.0 ms/search 12,945 ms/polish
  5,438 ms; **>=10× target NOT reached**; dataset differs from Wave10A
  reference (6.146/7.210/2.007/4.285×).
- **VS streaming API/CI/Docker:** `/api/v1/docking/batches` opt-in
  `vs_streaming`, `top_percent`, `vs_batch_size`, `vs_resume`; downloadable
  `vs_hits.csv`/`enrichment_ready.json`; 1,000-ligand resume hash/bytes
  identical, WAL clean, RSS <=512 MiB. PR #650 15 failed CI: 2 active fixes,
  9 jobs/5 legacy workflows retired `workflow_dispatch`, 4 jobs/3
  PR-trust workflows hybrid quarantined with active commercial API tests
  retained; required 9 workflows/20 contexts diff 0. Dockerfiles/scripts
  synced `v0.12.0-beta` with R4 inclusion; final post-sync Docker E2E
  confirmed label parity and R4 present.

## v0.11.0-beta — Step10 Wave 10A (CASF-2016/LIT-PCBA audits, Flex-in-ILS rotamers, GPU streamer, ROCm E2E, CI/maturity)

- **CASF-2016 local baseline (N=25/285 receptors available):** 285 affinity
  labels/ligands + 22,777 decoys in archive, only 25 receptor/complex PDBs
  locally present (260 gap, no fabrication). Reduced budget e4/p8:
  scoring Pearson r B0 `0.5596`, R3.5-MC-B0 `0.4624`, smina `0.4556`;
  docking power Top-1 B0 `11/25`, R3.5 `11/25`, smina `20/25`, PB top-1
  `24/25` each; ranking local 17 sequence-clustered groups (small n, mixed).
  Sealed CASF-85 cited separately.
- **Uncapped LIT-PCBA ESR1_ant (only local runnable target):** 4,980 ligands
  (100 actives/4,880 decoys, prevalence 0.02008), 4,979 scored (1 prep fail),
  CPU AVX2 fallback e4/p8: R3.5 EF1 `2.988`, EF5 `1.200`, BEDROC `0.048`,
  ROC `0.612`, PR `0.032`; paired smina subset N=200 prevalence 0.50 EF1
  `2.000`, EF5 `1.600`, BEDROC `0.877`, ROC `0.661`, PR `0.662` vs R3.5
  paired `2.000/1.000/0.749/0.637/0.617`; 14 targets not locally runnable;
  TP53 EF1=0 Step7 diagnosis chance-level false positives (179/179 scored).
- **Pose ranking-gap audit:** gaps Drug-like `81/398 (20.4% all; 24.3% of
  Best-Pol<=2)`, CASF-85 `25/85 (29.4%; 35.7%)`, Source C `34/87 (39.1%;
  63.0%)`; categories (fragment/hydrophobic/polar/high-rotor/clash proxy)
  and R4-PoseVS recommendations documented.
- **Metal-proximal cohort N=32 (31 paired, `<=4.0 Å`):** Top-1 `9/31 -> 7/31`
  (delta -2, McNemar p=.6875), top-5 `16/31 -> 19/31`, PB top-1
  `24/31 -> 25/31`, all-pose `116/155 -> 127/155`, **3 PB regressions →
  zero-regression gate FAIL**; metal distance med `2.384 -> 2.328 Å`,
  1.8–2.6 Å frac `0.774 -> 0.968`. Honest failure; default off.
- **Flex-in-ILS:** compact approximate rotamer table
  (`betelgeuze.compact_rotamer_library/1.0.0`, exact_dunbrack_2010=False,
  17 types excl GLY/ALA/PRO, 12×12 bins, zero external files) integrated in
  `ils_search.rs` (multi-rotamer seeding, discrete+continuous chi MC, joint
  exact f64 BFGS ligand+sidechain). Default-off bit-exact
  `max|Δscore|=0.0` on 1gpk/1h23/3ag9. 10-case A/B: rigid/wrapper/flex-ILS
  Top-1 `0/10` all; RMSD med `7.516/7.573 -> 5.971 Å`, wall mean
  `8.25/12.92 -> 1.69 s`; geometry max bond `2.15e-14 Å`, angle
  `1.08e-12°`, chirality `2.22e-15 Å³`. **PB Chem-Valid target 10/10 &
  50/50 NOT met** (raw 1/10 top-1, 10/50; restrained-MMFF 8/10 top-1,
  28/50, RMSD 7.942 Å). Default off; honest gap.
- **GPU VS batch streamer:** `vs_batch_streamer.py` (`stream_vs_batch`, ≤4096
  WG/wave, JSONL checkpoint/torn-line repair/resume). Real RX 6900 XT
  10,000-case (one real CASF 3zdg complex repeated for scale/index test):
  full `209.62 s` (40 batches, max WG 256, max VRAM 0.948 GiB); partial
  2,560 `52.96 s` + resume `150.62 s` identical results SHA/output bytes;
  second resume `0.37 s`.
- **N=200 polish profile:** reconstructed batch `4.676 s` (Wave C baseline
  4.843 s on different dataset documented); BFGS `4,434.9 ms (95.6%,
  328,794 evals, ~51.4/basin)`, prescreen `173.9 ms (3.7%)`, ScorerV2
  `0.0708 ms/eval` 99.5% of exact phase; Wave 10B roadmap to >=10×.
- **ROCm Docker + CI + maturity:** disk prune 44→70 GiB; real clean
  `Dockerfile.rocm` build succeeded (`betelgeuze-hip-ils:v0.11.0-beta`,
  2 build bugfixes); GPU passthrough E2E 19/19 (hip_ils available gfx1030,
  auth 401/Bearer 200, batch 3-ligand 1CRN launch_count 1, SDF downloads,
  pip check clean, zero-torch, fail-closed 400 metal/flex); CPU E2E 34/34.
  PR #649 CI audit: 13 Category A (4 workflow pin/matrix fixes, 9 non-owned
  escalated), Category B 1 + 49 macOS legacy workflows retired to
  `workflow_dispatch`; **required 9 workflows/20 contexts diff 0**.
  Maturity metadata on health/doctor/capabilities/OpenAPI.

## v0.10.0-beta — Step9 Wave C (water v2, metal strata, flexible sidechains, GPU-ILS 4× optimization, Dockerfile.rocm)

- **Binding-water v2 (`keep_binding_waters` default off):** deterministic filter
  (H-bond <=3.2 Å to >=2 distinct protein residues, burial >=8 heavy atoms
  within 6.0 Å, max 3 waters/pocket hard cap 4) + bounded C1 energy (bridge
  <=0.5 kcal/mol/water, displacement <=3.0 kcal/mol/water). Same 12-case
  CASF-85 A/B: Top-1 `7/12` off -> `6/12` on (-1, McNemar p=1.0), Top-1 RMSD
  median/mean `1.925/4.107 -> 2.098/2.992 Å` (mean improved; Wave B was
  `5/12`, median 3.650 Å, bridge sum -426.66), PB Chem-Valid `12/12` &
  `60/60` both (0 regressions); 3 waters/case, bridge sum bounded -19.17,
  displacement 0/12. Keep opt-in default off (still -1 Top-1 vs off).
- **Metal proximal strata (Wave B 22 cases):** active-site proximal <=4.0 Å
  N=3: Top-1 `0/3 -> 2/3`, RMSD median `3.652 -> 1.570 Å`, PB `3/3`/`15/15`
  both, metal-coord dist median `2.163 -> 2.305 Å`, 1.8–2.6 Å `100%`; remote
  N=19 `13/19 -> 12/19`, PB `19/19`/`95/95` both, 0 regressions.
- **Selective flexible sidechains (`flex_residues` default off):** new
  `flex_sidechains.py` + `rust_engine_v2/src/flex_sidechains.rs` (1–4
  `CHAIN:RESSEQ`, chi1–chi4, fixed backbone; flex atoms excluded from static
  3D grid, dynamic exact f64 ligand-flex/flex-background pair terms + joint
  ligand pose/chi optimization; invalid/missing/>4 -> `flex_residues_invalid`).
  Default-off bit-exact `1gpk/1h23/3ag9 max|Δscore|=0.0`. CLI `--flex-residues`,
  API single/batch, real pipeline hook `ScorerV2Session.joint_refine_poses`;
  metadata `flex_residues`/`flex_sidechains`/`flex_refinement`/
  `geometry_validation`/`chi_angles`. 10-case rotamer-perturbed flagship A/B:
  rigid vs flex Top-1 `0/10` vs `0/10` (honest no gain from wrapper refinement),
  PB Chem-Valid `10/10`/`50/50` both (0 regressions), max bond/angle/chirality
  deviations `5.97e-14 Å`/`3.89e-12 deg`/`0.0 Å³`, max chi change 60.5°,
  wall mean `10.018 -> 12.887 s` (joint refine mean 0.145 s). Keep opt-in
  default off.
- **GPU-ILS optimization (ROCm gfx1030):** Rayon `polish_basins_batch_parallel`
  (GIL released, single native call) cuts N=200 polish `24.24 -> 4.84 s`
  (~5.0×); register-tiled grid fill (N50 11.05 ms, N200 16.29 ms; exact
  parity preserved); restored 1-walker/64-lane search with optimized
  Pauli/FK/projection/BFGS ops (N200 search `43.02 -> 11.29 s`, N50
  `11.73 -> 3.04 s`). Clean speed (`cpu_avx2_ms / gpu_e2e_ms`, control =
  Wave A/B AVX2 4-thread, E2E incl H2D+grid+search+D2H+CPU polish): e64
  single 10-case `85.88 -> 23.36 s` **3.677×** (Wave B 1.626×); flagship
  N50 `27.41 -> 4.46 s` **6.146×** (Wave B 1.478×; monitor-on 3.969×);
  N200 `117.73 -> 16.33 s` **7.210×** (Wave B 1.742×; monitor-on 4.384×);
  fast e4/p8 N50 `5.46 -> 2.72 s` **2.007×** (Wave B 0.471×), N200
  `23.29 -> 5.44 s` **4.285×** (Wave B 1.099×). Parity grid `5.72e-6`,
  fixed-pose `<=5.15e-5`, batch==single/repeat bit-identical; accuracy
  CASF-85 30 cases `18/30` both, median RMSD `1.7295 -> 1.7243 Å`, PB
  `30/30` both, 0 regressions; VRAM peak `1.84 GiB`. Honest limits: search
  target met (11.29 s), N50 grid met, N200 grid 16.29 ms slightly over
  15 ms, polish 4.84 s slightly over 4 s, overall 8–20× not fully reached
  (6.15×/7.21×); rocm-smi polling inside timing slows kernels ~1.7× so VRAM
  probe runs separately (monitor-on Wave C reference recorded).
- **API GPU-ILS single batch launch + `Dockerfile.rocm` + viewer physics metadata:**
  `/api/v1/docking/batches` `hip_ils` same-receptor route launches one
  `run_hip_ils_docking_batch` call per <=4096 WG chunk (mock 20-ligand and
  real 3-ligand gfx1030 launch_count=1, all artifacts generated); fail-closed
  `hip_ils_unsupported_physics`/`hip_ils_unavailable`/`flex_residues_invalid`
  HTTP 400; CLI/API `--flex-residues`; `Dockerfile.rocm` ROCm 6.0.2 gfx1030
  two-stage Zero-Torch image (static contract + `docker build --check` pass;
  full image build not executed due host limits); existing CPU Docker E2E
  34/34 unchanged; viewer metal/water/flex badges + toggles.

## v0.9.5-beta — Step9 Wave B (metal coordination, binding waters, grid cache batch, ROCm GPU-ILS)

- **Opt-in metal coordination (`metal_coordination=False` default off):** smooth
  finite chelation potential (optimum ~1.95–2.35 Å) + short-range repulsion for
  Zn/Mg/Fe/Ca receptor metals and ligand O/S/N donor classes, active in boundary
  exact and 3D-grid f64/f32 ILS; default-off bit-exact gate on
  `1gpk`/`1h23`/`3ag9` `max |Δscore| = 0.0`. Exhaustive CASF-85 raw-cache metal
  subset (N=22) flagship `e=16/p=32` A/B: Top-1 `13/22` off → `14/22` on
  (+1; McNemar `p=1.0`), Top-1 RMSD median `1.533 → 1.483 Å`, external
  PoseBusters Chem-Valid `22/22` top-1 and `110/110` all-pose both arms
  (0 regressions), top-1 metal-coord min distance 1.8–2.6 Å fraction
  `4/15 (26.7%)` on vs `3/15 (20.0%)` off. **Keep opt-in experimental, default
  off** (uncalibrated, modest mixed signal). Evidence
  `benchmarks/docking_search_v2/evidence/step9_waveB_metal_water_ab.json`/`.md`.
- **Opt-in binding-site waters (`keep_binding_waters=False` default off):**
  deterministic pocket waters (`HOH/WAT/DOD/H2O` within pocket radius and
  `>=2` receptor polar contacts) tagged `bit4=0x10`; smooth water-bridge
  favorability + bounded finite displacement penalty (`<=12 kcal/mol`/pair).
  Deterministic first 12 CASF-85 pocket-water cases A/B: Top-1 `7/12` off →
  `5/12` on (`-2`, McNemar `p=0.625`), RMSD median `1.925 → 3.650 Å`,
  PB Chem-Valid `12/12` and `60/60` both (0 regressions); preserved waters 251
  (median 14/case), bridge contacts 11/12 cases, displacement 2/12.
  **Honest Top-1/RMSD regression; keep opt-in default off.**
- **Batch receptor-grid cache reuse + 500-ligand stress:** shared
  `NativeReceptorGridCache` per batch with `grid_cache_hits`,
  `grid_cache_misses`, `grid_cache_hit_rate`, `grid_precision`,
  `ligands_per_second` metadata; 500-ligand same-receptor API/SQLiteJobStore
  stress: 500/500 completed, 0 failures, hit rate `1.0`, ~59–62 ligands/s,
  SQLite integrity ok, WAL checkpoint `[0,0,0]`, 0 stale running/leases, RSS
  delta ~102–119 MiB (cap 512 MiB).
- **CLI/API options + fail-closed HIP ILS:** `--grid-precision {f64,f32}`,
  `--metal-coordination`, `--keep-binding-waters`,
  `--search-backend {rust_ils,hip_ils}` plus API single/batch fields;
  `search_backend="hip_ils"` HTTP 400 `hip_ils_unavailable` with no CPU fallback
  when unavailable; `features.hip_ils`/top-level `hip_ils` probes added.
- **Production Docker E2E hardened:** 34/34 checks including real 1CRN PDB,
  RCSB `1crn_ssbond.pdb` clean-receptor (`--clean-rcsb-receptor`: 3 SSBOND/6
  CONECT) and full `1crn_protein.cif` mmCIF scenarios with AUTH=1, 401/Bearer,
  `refine=True`, racemic ibuprofen pH 7.4 (2 R/S), `top_poses.sdf` downloads,
  `pip check` clean, Zero-Torch.
- **ROCm gfx1030 GPU-resident multi-ligand ILS v1:** `bg_hip_grid_build` +
  batch-primary `bg_hip_ils_search_batch` (ABI v3, ≤4096 WG/wave, 64-thread WG
  = 1 ILS walker, VRAM/LDS-resident search, zero host round-trips, CPU exact
  `f64` polish, zero-torch provider, RUNPATH `libamdhip64.so.6`). Parity vs Rust
  f32 oracle: grid smooth `max |ΔE|=5.72e-6` (<=1e-4), synthetic #5A
  metal/water `rec_flags` `9.54e-7` + exact round-trip, fixed-pose energy
  `<=5.15e-5` (<=1e-3), batch==single / repeated runs bit-identical.
  Accuracy CASF-85 first 30 flagship: CPU AVX2 `18/30` vs GPU `18/30`, median
  RMSD `1.7295 → 1.7243 Å`, PB Chem-Valid `30/30` both, 0 regressions.
  Speed (`cpu_avx2_ms / gpu_e2e_ms`, E2E includes H2D+grid+search+D2H+CPU
  polish): e=64 single 10-case total `86.06 s → 52.94 s` (**1.626×**, per-case
  median 1.321×); flagship batch N=50 ESR1_ago `27.37 s → 18.52 s` (**1.478×**),
  N=200 ESR1_ant `117.96 s → 67.73 s` (**1.742×**); fast screening e4/p8 N=50
  `5.51 s → 11.69 s` (**0.471× slower**), N=200 `23.42 s → 21.32 s`
  (**1.099×**); VRAM peak max `1.839 GiB` (<=12.8 GiB). Limits: `<2 ms` grid
  build target not met (`~1.3–47 ms` single, `~140–185 ms` 17-type batch),
  Pauli CSR host-built, CPU polish GIL-bound, 1 timed sample, dataset-specific
  `N_breakeven`; all claim flags False. Evidence
  `benchmarks/docking_search_v2/evidence/step9_waveB_gpu_ils_rocm_report.json`/`.md`.

## v0.9.0-beta — Step9 Wave A (CPU kernels/AVX2, stereoisomers, Docker E2E, diagnostics)

- **Flagship e=16/p=32 `guided_seeds` A/B (full 185 cases, zero-spin):**
  `CASF-85` (N=85) + `PB-Unseen-100` (N=100), 185/185 complete, 0 failures,
  fixed seed, 4 threads. `A0` (default) vs `A1` (`guided_seeds=True`): Top-1
  `PB-Valid & RMSD <= 2.0 Å` `45/85` vs `45/85` on CASF-85, `55/100` vs
  `55/100` on PB-Unseen-100, pooled `100/185` (54.1%) vs `100/185`; exact
  two-sided McNemar `p=1.0`; PB Chem-Valid top-1 `185/185` both arms; mean
  wall overhead `~78 ms` (paired; `guided_seeds` phase mean `67.8 ms`).
  The CASF-85 gap vs smina (`47/85`, `-2.4%p`) is **not closed**
  (`p=0.8318`). **Decision:** keep `guided_seeds` opt-in (default off);
  default promotion not supported. Evidence
  `benchmarks/docking_search_v2/evidence/step9_waveA_guided_e16_report.json`/`.md`.
- **Internal-coordinate `post_relax` replaces Cartesian No-Op:** rigid-body
  6-DOF + rotatable-torsion projected-gradient L-BFGS preserving bond
  lengths/angles/rings/chirality structurally, with strict geometry/RDKit
  gate + rollback. 30 CASF-85 flagship-budget cases: median Top-1 max-atom
  displacement `0.0578 Å` (all top-k `0.1028 Å`, gate `>= 0.05 Å` PASS),
  external PoseBusters Chem-Valid `30/30 -> 30/30` (0 regressions; 150/150
  poses), overhead mean `82.9 ms` / median `68.7 ms` / max `239.7 ms`
  (`<= 250 ms` PASS), Top-1 success flat `15/30 -> 15/30`, RMSD median
  `1.987 -> 1.983 Å` (mixed/tiny, no meaningful gain). **Honest outcome:**
  documented `experimental_deprecated`, default off. Evidence
  `benchmarks/docking_search_v2/evidence/step9_waveA_post_relax_internal.json`/`.md`.
- **Racemic/undefined stereoisomer enumeration:** opt-in
  `enumerate_stereoisomers` / `max_stereoisomers` in
  `betelgeuze_engine_v2/io/smiles_prep.py` (RDKit only-unassigned centers,
  deterministic canonical ordering, fail-closed
  `stereoisomer_limit_exceeded`), CLI `--enumerate-stereoisomers` /
  `--max-stereoisomers`, single-job + batch API unified ranking with
  `BETELGEUZE_ISOMER_INDEX` / `BETELGEUZE_ISOMER_SMILES` tags and
  `isomer_summary.csv` / `summary.json`. Racemic ibuprofen (pH 7.4) docks
  both R/S isomers; the 14-molecule × 4-pH (56-case) heterocycle truth table
  is unchanged.
- **Production Docker E2E + portable build arg:**
  `scripts/verify_product_docker_e2e.sh` adds `PRODUCT_API_AUTH_REQUIRED=1`
  (unauthenticated 401 + Bearer success), `refine=True`, real multi-residue
  protein, racemic ibuprofen pH 7.4 (2 stereoisomers), unified
  `top_poses.sdf` + `isomer_summary.csv` downloads.
  `Dockerfile.product` adds `ARG RUST_TARGET_CPU=""` (default portable
  x86-64 baseline SSE2; `--build-arg RUST_TARGET_CPU=x86-64-v3` enables
  AVX2/FMA).
- **CPU kernel optimizations (Rust):** flat CSR 3D cell grid + SoA
  coordinates, global cached Rayon thread pools, `NativeReceptorGridCache`,
  `grid_precision="f32"|"f64"` (default `f64`; exact polish always `f64`),
  and `x86-64-v3` AVX2/FMA build profile via
  `scripts/build_native_wheel.sh`; `doctor --json`
  `rust_native_cpu.build_info` exposes `arch_profile`/`target_features`.
  Parity on 10 cases (incl. `1gpk`, `1h23`, `3ag9`): `max |Δscore| = 0.0`.
  Measured `speedup = baseline_ms / optimized_ms` is separated into two
  workloads (`thread_count=4`, repeats=3 median, wall includes grid/cache
  build):
  (a) **`fast_screening_mc30`** (`exhaustiveness=8, mc_steps=30,
  n_polish=6`; grid-cache-dominated screening, baseline grid-build wall
  share `70.2%`): 10-case single `1.297×` portable / `1.386×` AVX2; 50-ligand
  same-receptor batch `5.207×` portable / `5.665×` AVX2 (preserved phase
  speedups grid/cache `1.443×`/`1.482×`, ILS `1.023×`/`1.217×`, polish
  `1.159×`/`1.236×`; fresh rerun confirms `1.299×`/`1.316×` single and
  `5.319×`/`5.399×` batch);
  (b) **`flagship_e16_p32`** (frozen flagship budget `exhaustiveness=16,
  mc_steps=0` auto/full, `n_polish=32`; ILS-dominated 95.0% single / 83.7%
  batch baseline wall share): 10-case single baseline `40924.53 ms` →
  portable `38168.79 ms` (**`1.072×`**; ILS `1.063×`, polish `1.139×`, grid
  `1.403×`) / AVX2 `32880.04 ms` (**`1.245×`**; ILS `1.239×`, polish
  `1.226×`, grid `1.473×`); 20-ligand `ESR1_ago` same-receptor batch baseline
  `17680.11 ms` → portable `15185.01 ms` (**`1.164×`**; ILS `1.034×`, polish
  `1.116×`, grid-incl-cache `8.528×`) / AVX2 `12920.63 ms` (**`1.368×`**;
  ILS `1.224×`, polish `1.211×`, grid-incl-cache `8.579×`).
  Flagship Top-1 diagnostic on the 10-case cohort is `5/10` all variants
  (median RMSD `3.062`/`3.058`/`3.045 Å`); prior `f32` search + `f64` polish
  diagnostic preserved (n=10: 3/10 baseline vs 5/10 both optimized arms);
  exact `f64` polish at f32-selected flagship poses `max |Δscore| = 0.0`.
  Evidence
  `benchmarks/docking_search_v2/evidence/step9_waveA_cpu_kernel_speedup.json`.
- **Viewer batch results table:** ligand/SMILES, charge, stereoisomer count,
  Top-1 score, status filter/sort, row-click pose switching, bulk CSV and
  unified SDF download for `/api/v1/docking/batches`.
- **ROCm pivot ADR:** `ADR-0001` marked `Superseded by ADR-0002`;
  `docs/adr/ADR-0002-gpu-resident-ils-rocm.md` specifies RX 6900 XT
  (`gfx1030`) `hip_grid_build` + `hip_ils_search` GPU-resident ILS design.
- **Boundary:** sealed benchmark tables/numbers, model weights,
  `claim_safe=False`, `calibrated=False`, `scientifically_validated=False`,
  `scientific_validity_green=False`, `product_qualified=False` unchanged.

## v0.8.1-beta — Step8-P1 adversarial fixes (sealed evidence unchanged)

- **`post_relax` chemistry-preserving gate:** added covalent bond-length/angle/
  ring/chirality harmonic restraints, strict pure-geometry + RDKit topology/
  sanitization/isomeric-stereo + steric-clash post-step/final reject gate with
  atomic rollback, and pipeline bond-topology wiring. Deterministic 30
  CASF-85 + 30 PB-Unseen-100 external PoseBusters proof: **60/60 → 60/60
  PB Chem-Valid, 0 regressions**, accepted 237 / rejected 63
  (`rejected_chemistry_count=63`), rankings/scores unchanged, deterministic
  60/60, zero-torch 60/60; ~1 s/case overhead honestly reported. Evidence:
  `benchmarks/docking_search_v2/evidence/step8_p1_post_relax_pb_regression.json`
  + `.md` (fast `e=4/p=8` diagnostic budget, not comparable to sealed
  `e=16/p=32` tables).
- **pH-aware approximate-pKa SMILES preparation:** `smiles_prep` now branches
  deterministic uncalibrated pKa heuristic rules at requested `ph` in `[0,14]`
  instead of silently hardcoding pH 7.4; `off` and legacy policy id
  `ph74_heuristic` accepted values unchanged. Regression: aspirin pH 2.0/7.4/
  12.0 → charge 0/−1/−1; ethylamine → +1/+1/0; CLI `--ph` help/tests and API
  OpenAPI/health/error metadata aligned; pH preparation remains uncalibrated
  research input only.
- **Packaging/API/Docker honesty:** unified `rdkit==2022.9.5` across
  `requirements-package.txt` and all `pyproject.toml` optional extras
  (`research`, `assay-development`, `train`); isolated clean-venv `pip check`
  reports `No broken requirements found` with torch absent. API OpenAPI/health/
  errors document grid-scoring-only `hip_batch` scope and the pH-aware
  contract. Added `scripts/verify_product_docker_e2e.sh`: clean Docker build
  plus live `/api/v1/docking/jobs` SMILES → `prepared_ligand.sdf`/
  `preparation.json`/`top_poses.sdf` download verification.
- **HIP RPATH/tests/inverse metric:** `native/CMakeLists.txt` sets ROCm
  `BUILD_RPATH`/`INSTALL_RPATH` (engine + standalone provider verified with
  `env -u LD_LIBRARY_PATH`); HIP test harness no longer guesses `/tmp` builds
  and discovers only via explicit `BETELGEUZE_HIP_PROVIDER_LIBRARY`/`--library`
  (plain `pytest tests/unit/test_step7_hip_rocm.py` 0 failed; explicit library
  real parity 7 passed). Fixed `hip_speedup_vs_cpu_if_gt_1` to
  `cpu_median / hip_median` (N=10/50/200: 0.0252/0.0581/0.0703, all <1 —
  slower-than-CPU honest note retained; parity `max |Δ|=1.78e-15` unchanged)
  with arithmetic-invariant unit tests and regenerated evidence report.
- **Phase 2 design ADR:** added `docs/adr/ADR-0001-persistent-receptor-grid-
  gpu-batch.md` for persistent receptor-grid GPU session + 1,000–10,000
  VRAM-resident pose batch (grid-scoring scope only, opt-in/default off,
  fail-closed, zero-torch, claim flags false); design only, not shipped code.
- **Boundary:** sealed benchmark tables/numbers, VS enrichment diagnostics,
  `claim_safe=False`, `calibrated=False`, and `scientifically_validated=False`
  remain unchanged.

## v0.8.0-beta — Step7 SMILES/pH UX and real HIP gfx1030 validation

- **CLI SMILES + pH heuristic:** added `betelgeuze dock --smiles <SMILES>`
  (exactly one of `--ligand`/`--smiles`), `--ph` in `[0, 14]` (default `7.4`),
  and `--protonation-policy off|ph74_heuristic` (default `ph74_heuristic`).
  The CLI lazily calls `betelgeuze_engine_v2.io.smiles_prep.prepare_ligand_from_smiles`,
  writes `prepared_ligand.sdf` into the output directory, passes that path to
  the docking pipeline, and reports `"preparation"` metadata (status,
  prepared SMILES, formal charge, applied rules, salt/tautomer/stereo
  warnings, claim flags `False`). `betelgeuze-dock dock` inherits this path.
  pH heuristic preparation is uncalibrated input preparation only, not a
  validated protonation state or binding-affinity claim.
- **Viewer SMILES UX:** added ligand SMILES input, pH 7.4 heuristic toggle
  (default checked), preparation status/rules/warnings display, an in-browser
  schematic 2D preview (no RDKit JS dependency), and a `prepared_ligand.sdf`
  artifact link while preserving file-upload ligand mode and every earlier
  viewer control/auth/pose UX.
- **API SMILES fields:** API requests can send `ligand_smiles`, `prepare_ph`,
  and `protonation_policy` instead of a ligand upload, with `preparation`
  metadata returned in job payloads; all claim flags remain false.
- **Real ROCm 6.0.2 / gfx1030 HIP provider:** built the native engine and
  standalone `libbetelgeuze_hip_provider.so` with `BG_ENABLE_HIP=ON`,
  `BG_ENABLE_HIP_SAFE=ON`, gfx1030 (RX 6900 XT), and pinned ROCm 6.0.2
  device libraries; fixed HIP link/PIC/device-lib wiring and completed the
  ScorerV2 affinity-grid ABI (rep-only core pairs, electrostatic constant,
  256-ligand batch support, vendor sync, and Python provider discovery via
  `BETELGEUZE_HIP_PROVIDER_LIBRARY`). Measured `hip_safe`/`hip_fast` vs Rust
  CPU `scorer_v2` parity is within `max |Δ| = 1.78e-15` and relative
  `2.57e-16` (all eight terms, deterministic repeats exact, `<=1e-12`).
  On the synthetic N=10/50/200 throughput fixture, `hip_fast` measured
  representative medians of ~4–17 ms vs Rust CPU 4-thread ~0.1–1.0 ms — slower
  than optimized Rust CPU on this small workload, with no speedup claimed
  (exact values in the evidence report).
  `BETELGEUZE_HIP_PROVIDER_LIBRARY` makes `betelgeuze doctor --json` report
  `features.hip_batch.available=true` on visible gfx1030; CPU-only/default
  environments remain fail-closed stub (`available=false`,
  `backend_status="fail_closed_stub"`, no CPU fallback). Full run evidence:
  `benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json` (all
  claim flags false).
- **P2 reduced-budget 4-way ablation (§3c):** added the honest diagnostic
  summary (`e=4/p=8`, 272 cases, `wave4_ablation_report.json`/`.md`) to
  `BENCHMARK_CARD.md` §3c: no option met `p<0.05` + PB Chem-Valid
  non-regression + reasonable benefit; `post_relax` degraded PB Chem-Valid
  top-1 (`64/85`, `74/100`, `82/87`) and `guided_seeds` was mixed/neutral.
  Both remain opt-in defaults off, not promoted to default; reduced-budget
  numbers are not comparable to sealed e16/p32 tables.
- **Bounded LIT-PCBA VS enrichment diagnostic (§3d):** deterministic
  5-target subset (ESR1_ago 13/100, ESR1_ant 100/100, MTORC1 97/100,
  PPARG 27/100, TP53 79/100; pooled `N=816` = 316 actives + 500 decoys; all
  actives retained, deterministic first 100 decoys/target, inflated 38.7%
  prevalence). Fast screening budget (`e=4/p=8`, single thread,
  `refine=False`, `top_k=1`, `max_conformers=1`, `v2+ils+r35`) vs `smina`
  Vina (`exhaustiveness=4`, `num_modes=1`, `seed=7`, `cpu=4`) on identical
  pH 7.4-heuristic prepared SDFs/receptors/pockets, 0 failures. Pooled
  Betelgeuze EF1% `1.435` vs smina `1.722` (**worse**), EF5% `1.512` vs
  `1.134`, BEDROC(80.5) `0.600` vs `0.489`, ROC-AUC `0.603` vs `0.596`,
  PR-AUC `0.492` vs `0.457`, mean wall `2.107` vs `5.186 s/ligand`
  (~2.46× faster); per-target mixed (EF1% Betelgeuze/smina: ESR1_ago
  `4.346/0`, ESR1_ant `1.000/2.000`, MTORC1 `1.015/0`, PPARG `4.704/0`,
  TP53 `0.000/2.266`; BEDROC: `0.250/0.000`, `0.465/0.854`, `0.594/0.245`,
  `0.983/0.074`, `0.362/0.888`). Pooled concatenation is diagnostic only and
  uncalibrated; conditional bounded subset, not comparable to full-library
  LIT-PCBA or sealed e16/p32 tables; no default/affinity/claim promotion.
  Reports: `benchmarks/docking_search_v2/evidence/vs_enrichment_report.json`
  + `.md` (`claim_safe=False`, `calibrated=False`,
  `scientifically_validated=False`).
- **Integrated SMILES E2E and batch coverage:** committed integrated CLI/API
  SMILES→pH 7.4→dock E2E (`tests/integration/test_step7_integrated_smiles_e2e.py`)
  and 100-ligand batch failure-isolation/artifacts/metrics/stale-recovery
  coverage (`tests/integration/test_step7_api_smiles_batch.py`), plus
  zero-torch preparation tests (`tests/unit/test_step7_smiles_prep.py`).
- **Sealed benchmark boundary unchanged:** no benchmark table/number,
  `CASF-85` disclosure, Source C limitation, or claim caveat is altered; the
  `v0.7.1-beta` and `v0.7.0-beta` notes below remain historical context.

## v0.7.1-beta — Public Beta hotfix

- **Runtime `rdkit` dependency:** declared/installed `rdkit` as a product
  runtime dependency for chemistry and preparation paths instead of relying on
  an absent optional package. Zero-Torch CPU-Slim remains: `torch` is never
  installed or imported in the CPU-Slim image or default runtime, and
  `torch==2.6.0` remains isolated in `requirements-torch.txt` and the
  optional `train`/`gpu` extras, never in `requirements-package.txt`.
- **Fixed `httpx` API requirement:** corrected the API server dependency
  declaration so the API runtime installs a valid `httpx` requirement.
- **Deterministic worker shutdown/recovery race fix:** ordered worker
  shutdown, lease release, and stale-lease recovery so concurrent
  shutdown/recovery cannot race or strand a job in `running`; terminal state,
  lease cleanup, and recovery outcomes are deterministic.
- **`claim_safe_reason` scorer_v2 wording:** updated the pipeline
  `claim_safe_reason` description to name the uncalibrated `scorer_v2`
  chemistry-aware pose-ordering proxy score and state explicitly that it is
  not a calibrated or validated binding affinity. `claim_safe` remains
  `False`; no scientific validity, calibrated free-energy, or affinity claim
  is added.
- **Unchanged boundaries:** all sealed benchmark tables and numbers, the
  `CASF-85` regression disclosure, Source C limitations, claim caveats, and
  the fail-closed HIP batch behavior (no CPU fallback) remain unchanged. The
  `v0.7.0-beta` release notes below are preserved as historical context.

## Unreleased

- **Product waves and v0.7.0-beta release:** consolidated the
  Zero-PyTorch v2 + Rust ILS + R3.5-MC-B0 product surface across Waves 1–4:
  mmCIF receptor ingest, batch docking API with lease-based worker recovery,
  viewer auth/pose UX/SDF download, and the CPU-Slim multi-stage Rust product
  image (`Dockerfile.product`). The CPU-Slim image installs
  `requirements-base.txt`/`requirements-api.txt`/`requirements-package.txt`
  with torch removed; `torch==2.6.0` is isolated in `requirements-torch.txt`
  and optional `train`/`gpu` extras and is never installed or imported in the
  product image.
- Added opt-in Wave 4 feature controls (default off, all claim flags remain
  false): `guided_seeds` (`--guided-seeds`, deterministic guided anchors for
  Rust ILS), `post_relax` (`--post-relax`, uncalibrated GBSA-proxy
  post-relaxation via `betelgeuze_engine_v2.physics.gb_numpy`, not a binding
  free-energy or affinity claim), and `hip_batch` (opt-in HIP batch provider
  `hip_safe` binary64 / `hip_fast` multi-ligand batch with `BG_ENABLE_HIP=ON`;
  CPU-only environments expose a fail-closed stub with no CPU fallback and
  reject `hip_batch=true` with HTTP 400). `/api/v1/health` and
  `betelgeuze doctor --json` expose zero-torch feature probes and booleans.
  Sealed benchmark tables, `CASF-85` regression, Source C limitations, and all
  scientific validity/claim flags are unchanged.
- Froze a non-consuming native fixed64 CPU qualification-v4 profile for the
  complete 64-slot proposal, geometric-admission, rigid/V7-refinement,
  eight-term Scorer-v1, validity, stable-Top-K, and direct-RMSD-clustering
  graph. Its compiled synthetic fixtures preserve both 64/0 and 48/16
  generated/typed-failure denominators, compare backend-independent scientific
  projections between the C++ reference and Rust CPU paths, require exact
  repeat decisions and bounded numeric parity, and time persistent contexts in
  paired AB/BA order. CI verifies and unit-tests the implementation but cannot
  consume the 25-sample profile; all molecular, reservation, qualification,
  benchmark, product, HIP-device, and claim authority remains false.
- Hardened the synthetic CPU profile-v3 runner into an account-scoped
  exactly-once transaction: the attempt is atomically consumed before
  preflight, one live result can publish only once, and no decision is returned
  until the artifact and cross-bound terminal state are durable. Added the
  isolated CPython 3.10 bootstrap, underlying GitHub Actions denial, and a
  bounded no-symlink offline artifact reader. All molecular, benchmark,
  qualification, product, and claim authority remains false.
- Invalidated the former 298-case blind designation after discovering and
  hash-verifying a pre-freeze complete 300-case/900-row report. All historical
  300 cases are now development/diagnostic-only.
- Froze the result-uninspected 128-case archive complement, including exact
  input hashes, seeds, ligand profiles, and a self-hashed manifest.
- Added fail-closed `fresh-internal-blind-holdout` execution, explicit rejection
  of the historical subset, and a solo-development Stage 0 governance mode.
  Solo evidence is internal/provisional; external review remains required for
  public claims and product promotion.
- Added a receipt-bound V6 hybrid rigid-refinement lane for historical
  development. Retained V2 source poses remain in the denominator; expanded
  clearance is selected only for a duplicate V3 variant or for a variant whose
  baseline quartic overlap penalty is at most `2^-12` and the clearance
  configuration strictly reduces its own initial-to-final objective. The policy
  uses no native-pose, PoseBusters, or
  RMSD value at runtime and remains non-claim-bearing while the Stage 0 gates
  are blocked.

## 0.2.0rc5 — Native CPU batch scorer release candidate

### Changed

- Added an explicit Python-reference/Rust-CPU backend contract without changing
  the eight Scorer v1 terms, weights, candidate denominator, or score identity.
- Added one-pass 64-candidate batch scoring, backend-bound term receipts, and a
  separate fail-closed `betelgeuze-engine-v2-native` PyO3 wheel.
- Kept the Rust backend non-claim-bearing until development-corpus parity,
  performance qualification, Stage 0 refreeze, and independent review. This
  does not establish docking accuracy, scientific validity, or product readiness.

## 0.2.0rc4 — Public redocking diagnostic-contract release candidate

### Changed

- Froze a 64-slot Engine V2 candidate ledger for each public redocking case.
  Every successful proposal retains its score, score-term receipt, pose hash,
  PoseBusters RMSD and validity outcomes, and H-bond count; failed slots remain
  in the denominator with a typed search-stage outcome.
- Added complete-denominator preparation, charge, H-bond feature,
  candidate-generation, proposal-oracle, validity-aware oracle, scoring-regret,
  and selection-regret metrics. The same diagnostics are reported for frozen
  heavy-atom, rotor, and RDKit ring-count subgroups.
- Bound the score-ranked Top-5 Engine V2 result to the exact retained candidate
  rows and excluded all-candidate diagnostic evaluation time from the engine
  runtime boundary.
- Advanced the frozen cohort, policy, report, runner, execution receipt,
  capability snapshot, and implementation-stage identities without bundling
  the 298-case blind-holdout result.
- Reverified the two observed cases from an empty output root as
  engineering-only smoke. This does not establish benchmark performance,
  scientific validity, product qualification, or customer readiness.

## 0.2.0rc3 — Public redocking evidence-correctness release candidate

### Changed

- Added a frozen 300-case PoseBusters redocking evaluation contract selected
  deterministically from the published 308-case journal subset before results.
  It binds the external archive and identifier bytes, requires exactly five
  artifact-hashed ranked poses for Engine V2, Vina, and GNINA, explicitly
  records that internal search effort is not equal, retains all engine/case
  failures, and emits deterministic
  bootstrap confidence intervals for Top-1/3/5 RMSD and valid-pose success,
  top-pose geometric/chemical validity, runtime, ligand-size and rotor
  subgroups, and paired Engine-V2-versus-baseline deltas. Source-ligand hashes
  and RDKit-2022.09.5 strict-rotor profiles are frozen before execution. A local
  runner verifies and materializes the public source, serializes
  Engine V2 poses, launches the two external modes, and retains receipts. It
  binds the full Engine V2 Python source closure and external timeout, enforces
  one Torch CPU, aligns runtime boundaries before evaluation, separates
  evaluator failures from engine failures, and explicitly records that the
  ligand-derived sphere and external autobox are not identical search
  geometries. The runner now prepares explicit claim-blocked receptor
  residue-charge proxies and conserved RDKit Gasteiger ligand charges before
  Scorer v1, exports five score-ranked offline proposals while retaining
  evaluator validity failures, records exact
  per-case commands, freezes the complete evaluator dependency versions, and
  advances strict PDB parser semantics to 1.1.0. No structure data or
  performance result is bundled or scientifically promoted. Report
  construction now rejects per-row CPU/timeout policy drift, binds the exact
  pinned Torch build (including the official `2.6.0+cpu` package tag),
  quarantines stale external outputs before reruns, and marks cross-process
  runtime boundaries non-comparable. Public report reconstruction now rejects
  unsupported Torch builds, boolean-as-integer policies, and commands
  cross-wired to another engine mode; unevaluated PoseBusters cells abort
  evidence construction rather than becoming truthy validity results. Row
  receipts now include a hashed boot-session/runtime environment identity,
  including CPU affinity/model, selected runtime-variable hashes, the Python
  executable, and loaded shared-file identities. The evaluator identity hashes
  every installed-file record in addition to exact package versions.
  PoseBusters cells are validated eagerly before
  reduction, and case-specific input path names and
  GNINA's base scoring mode are checked in complete-report construction. The
  two observed cases are now an explicit engineering-smoke subset, the
  remaining 298 cases are the designated primary holdout, and all-300 metrics
  are supplementary descriptive. Report reconstruction validates all four case
  inputs against a frozen per-case materialization-receipt manifest and checks
  each engine command against the same frozen, report-validated base-plus-index
  case seed.
  Materialized inputs are private, read-only files opened once and consumed
  through pinned descriptors, with path/inode/hash checks around every
  engine/evaluator window. PoseBusters receives RDKit molecules decoded
  directly from pinned bytes. Because GNINA requires filename suffixes for
  Open Babel format selection, its inputs use read-only hard-link aliases to
  those exact pinned inodes under an inherited private-directory descriptor;
  alias identity is checked and Linux inotify makes any write, attribute, or
  directory-entry mutation fail closed. GNINA itself runs only from an open
  descriptor for a private SHA-256-named staged copy; its pathname, inode,
  mode, and hash are revalidated around every launch and before report
  creation. Atomic artifact writes use descriptor-anchored exclusive temporary
  files; managed output paths reject symlink ancestors, external output uses
  an inherited directory descriptor, and cleanup unlinks only the expected
  files. Row-cache reads are disabled because a local self-hash is not an
  independent trust anchor, which also prevents cross-boot timed-row reuse.
  Incomplete Engine V2 ranked pose sets are classified by typed exception.
  Public report construction now accepts only exact fresh-run
  `VerifiedPublicRedockingCaseExecution` receipts rather than arbitrary raw
  result rows. Each receipt binds the complete outcome/runtime/pose hashes to
  its frozen materialization, implementation, evaluator, and one common
  environment identity; mutated or cross-wired receipts fail before metric
  derivation. The frozen Engine V2 failure-code set now includes the runner's
  typed input-parse failure code.
  Engine V2 pose hashes and PoseBusters outcomes now use the same
  `O_NOFOLLOW`-pinned serialized payload. New invocations atomically quarantine
  a prior canonical full report before preflight, and fresh Engine V2 attempts
  quarantine prior canonical poses, so failures cannot leave stale success
  evidence active. Partial-summary filenames now bind an exact ordered-case
  selection digest rather than only the slice length.
  Local row-receipt SHA-256 values are diagnostic integrity checks rather than
  signatures or independent provenance attestations.
- Added an authenticated energy-based local-refinement adapter that connects
  docking proposals to the bounded CPU reference minimizer. It retains exact
  pre/post coordinates, initial/final/delta energy, maximum displacement,
  coherent convergence and evaluation counters, implementation source,
  immutable parameter fingerprint, effective step/config identity, and a
  failure-complete attempt receipt. The Scorer v1 guided-search integration
  binds every generic success or failure row to its exact attempt without
  dropping the candidate denominator. Parameter identity also participates in
  the generic refiner contract and search fingerprint, and refined coordinates
  carry recomputed torsion metadata. This stage minimizes ligand-internal
  reference energy only; receptor--ligand interaction energy is not included.
- Added an authenticated, deterministic Scorer v1 pose-ordering contract with
  separate typed-vdW, electrostatic, directional hydrogen-bond, hydrophobic,
  desolvation-proxy, torsion-energy, ligand-strain, and weak-pocket-prior terms.
  It requires complete charge-conserving explicit partial charges, binds the
  exact receptor subset and source systems, preserves a per-candidate term
  receipt, derives periodic torsion terms from final coordinates, revalidates
  retained decompositions against the active scorer, and retains the full
  success/failure denominator when used with guided placement.
- Authenticated known-pocket docking now has a deterministic interaction-guided
  proposal layer. Bounded graph features drive donor/acceptor, opposite-charge,
  connected hydrophobic-patch, aromatic-plane, and principal-shape placements
  while the existing Haar/spherical uniform generator remains an exact
  fallback. Context, policy,
  per-proposal mode, selected atom anchors, requested and observed anchor
  distances, feature counts, proposal fingerprints, budget, and search authority
  are cross-wired through immutable receipts. Proposal generation rederives the
  feature context from the required bound receptor and ligand systems before
  accepting it. Receptor topology work uses a bounded pocket-local two-hop
  adjacency, and sampled degenerate guidance falls back per candidate.
- A capability-gated deterministic ETKDGv3 conformer-preparation contract now
  generates an energy-ranked, heavy-atom Kabsch-RMSD-diverse ensemble with
  stable conformer IDs and an exact prepared-state receipt. It rejects
  oversized, disconnected, ambiguously stereochemical, and macrocyclic inputs;
  binds complete conformer records to their coordinate models; and has a pinned
  RDKit CI lane. RDKit remains an explicit lane dependency rather than a default
  Engine V2 dependency.
- The authenticated torsion derivation schema and policy advance to `3.0.0`.
  Every ligand bond now receives a canonical rotor disposition. Bounded graph
  rules exclude amide, urea, carbamate, sulfonamide, conjugated, ring, aromatic,
  non-single, hydrogen, terminal-heavy-atom, and stereo-constrained bonds while
  retaining eligible non-terminal aliphatic single bonds. The receipt binds the
  complete parent array so each rotatable child is checked against its exact
  parent bond, and charge-separated sulfonamide resonance forms are recognized.
- The provisional authenticated torsion derivation schema and policy advance to
  `2.0.0`. Ordinary ring systems are now retained as rigid components,
  ring-external eligible single bonds remain rotor candidates, and detected
  ring systems of 12 or more atoms conservatively fail closed so shorter
  alternate paths cannot hide an unsupported macrocycle. Receipts now include
  canonical ring bonds, disjoint rigid-ring atom sets, the maximum ring-system
  atom count, and the maximum detected shortest cycle size.

### Scientific boundary

This stage does not add ring-conformer or macrocycle sampling, scientific
conformer-quality, guided-placement, docking-score validation, or committed
benchmark evidence. Guided chemical features and Scorer v1 terms are bounded auditable
heuristics; Scorer v1 is not a calibrated energy, affinity, or free-energy
estimate. Energy-based local refinement is not evidence of docking improvement
and does not minimize receptor--ligand interaction energy. The 300-case
redocking contract and runner are an execution work surface, not a bundled
performance result or scientific validation.

## 0.2.0rc2 — Runtime identity release candidate

### Added

- A standard-library-only runtime byte-identity materializer for the active
  Python executable and standard library, the root-owned OpenSSL executable,
  and every `RECORD`-declared cryptography, NumPy, and Torch distribution
  payload. The isolated bootstrap measures these bytes before package or
  third-party imports; run-start and the bounded runner remeasure the exact six
  signed rows before evaluation.
- Explicit result-receipt semantics that distinguish content-mutation detection
  through a required out-of-band SHA-256 from same-UID pathname/inode
  replacement resistance, which remains unestablished without privileged or
  immutable storage.
- Sensitive-path CODEOWNERS coverage and a documented branch-protection review
  policy for independent human approval and unresolved-thread closure.
- Authorization builders now round-trip their newly signed receipt through the
  public verifier before returning it, rejecting invalid lifetime, identity,
  dependency, or signature combinations at construction time.

### Changed

- The distribution version is `0.2.0rc2`, separating the runtime-byte-identity
  and Ed25519 trust boundary from the accumulated `0.2.0rc1` surface.

### Scientific boundary

`0.2.0rc2` remains an internal CPU reference release candidate. Runtime byte
identity, signatures, packaging reproducibility, and governance policy do not
establish calibrated force-field accuracy, minimization validity, docking or
ranking validity, public benchmark performance, or customer readiness.

## 0.2.0rc1 — Release candidate

### Added

- Ed25519 public-key verification for minimization-validation review,
  authorization, and network-isolation attestations. Signing uses external raw
  32-byte private seeds while verifier trust anchors contain only raw public
  keys; the isolated stdlib bootstrap verifies the first authorization with a
  root-owned OpenSSL executable before importing package or third-party code.

- Failure-inclusive minimization-validation result writer and reader with raw
  signed-chain, live environment, runner-start, and canonical observation
  re-verification; atomic private nonce-bound persistence; exact external hash,
  revocation, and supersession checks; and no production result or claim
  promotion.

- Versioned all-atom contracts, canonical system/topology/coordinate identities,
  and provenance invalidation on coordinate changes.
- Bounded sparse neighbor geometry with periodic image-shift gradients.
- Scalar-energy AI reference primitives, matrix-free projection, torsion,
  temporal, and physics-gate contracts.
- Fail-closed CPU orchestration, strict runtime/checkpoint fingerprints, and an
  isolated wheel for Python 3.10–3.12.
- Bounded PDB and SDF V2000 ingest, canonical JSON round-trip, and strict writers.
- Docking problem/search-space/proposal identities, score semantics, pose
  metrics, pose-validity checks, and failure-complete bounded search ledgers.
- Typed benchmark metrics, stable case seeds, artifact verification, deterministic
  confidence intervals, and optional signed reports.
- Frozen four-case public redocking protocol identities, fixed-receptor-frame
  symmetry-aware RMSD/validity endpoints, scorer-source hashes, and
  failure-inclusive denominators without
  data bundling, benchmark execution, results, or scientific promotion.
- Explicit reference bond, angle, torsion, Lennard–Jones, and screened-Coulomb
  equations with autograd forces and fail-closed applicability contracts.
- Frozen H5 parameter-origin/runtime-envelope record with seven exact source
  hashes, caller-supplied value provenance, executable admission semantics, and
  explicit separation from the unparsed Sage candidate, scientific chemical
  applicability, parameter fitting, and force/energy validation.
- Frozen CPU reference energy/force contract-validation protocol with seven
  synthetic fixture profiles, twenty mutation contracts, twenty-seven
  failure-inclusive cases, nineteen predefined float64 metrics, exact H5
  dependency identity, independent-oracle/result-receipt requirements, and a
  closed validation-execution and parameter-fitting authorization gate.
- Exact CPU validation fixture materialization covering all seven fixtures,
  twenty mutations, twenty-seven cases, and fifty-nine deterministic runtime
  variants, plus a source-bound standard-library-only analytic oracle with
  forward-mode exact forces and an AST-enforced evaluator/protocol/third-party
  import boundary. No comparison result or scientific promotion is created.
- Frozen fourteen-case CPU minimization-validation inputs with an exact
  materializer and a separately source-bound standard-library reference for
  constraint/tangent-force projection, fixed-Born energy/forces, bounded
  backtracking, fail-closed identities, and checkpoint/restart. Test-only
  endpoint comparisons are implementation checks, not validation results or
  scientific promotion.
- Frozen independent-review attestation contract for the minimization artifacts,
  with exact source-binding identity, ordered technical checks and limitations,
  author/reviewer separation, out-of-band Ed25519 public-key trust, and a
  30-day maximum validity. No key, attestation, authorization, result, or claim
  promotion is bundled.
- Frozen CPU-only, network-disabled execution-environment and failure-inclusive
  result-receipt contracts for the exact fourteen-case minimization matrix and
  ten predefined metrics. Both implementation input identities, all failure
  rows, iteration/evaluation ledgers, and future review/authorization bindings
  are required; no authorization contract or receipt, environment/result
  receipt, runner, observed value, or claim promotion is bundled.
- Frozen Ed25519 single-run minimization-validation authorization contract
  binding a verified nonexpired review, pairwise-distinct author/reviewer/
  operator identities, exact code/runner/dependency and receipt-contract
  identities, a 24-hour maximum lifetime, external revocation sets, and a
  one-time nonce. No operator key, signed receipt, nonce reservation, execution,
  result, fitting authorization, or claim promotion is bundled.
- Local POSIX atomic one-time nonce reservation for minimization validation that
  re-verifies raw signed review and authorization artifacts before writing one
  canonical mode-0600 record beneath a caller-provisioned effective-UID-owned
  mode-0700 root with `O_EXCL`, `O_NOFOLLOW`, file `fsync`, and directory
  `fsync`. Duplicate/external nonce consumption fails closed and no release or
  delete API, production root, key, signed artifact, reservation, or execution
  is bundled.
- Fail-closed minimization-validation run-start re-verification that binds the
  raw signed review and authorization, durable nonce record, exact CPU-only
  deterministic runtime, a maximum-five-minute operator-signed network-
  isolation attestation, and one canonical mode-0600 secret-free environment
  receipt persisted with exclusive no-follow creation and file/directory
  `fsync`. No key, attestation, production root/receipt, bootstrap runner,
  execution, result, fitting authorization, or claim promotion is bundled.
- Frozen independent-review attestation contract binding the exact validation
  artifacts, ordered review checks and limitations, implementation-author and
  reviewer identity separation, out-of-band reviewer trust, HMAC-SHA256
  integrity, and a 30-day maximum validity window. No trusted key, attestation,
  execution authorization, validation result, or scientific promotion is
  bundled.
- Frozen single-run execution-authorization receipt contract binding a verified
  review to a pairwise-distinct operator identity, exact code/runner/environment/
  result/dependency hashes, HMAC-SHA256 integrity, a 24-hour maximum lifetime,
  external receipt/review revocation sets, and an unused one-time nonce. No
  operator key, receipt, reservation root, or production reservation is bundled,
  and execution remains disabled.
- Frozen CPU execution-environment and failure-inclusive result-receipt
  contracts binding the exact protocol, authorization, materialization, 27-case,
  59-variant, and 19-metric identities. No production receipt, durable production
  observed value, execution, or claim promotion is provided.
- Atomic local POSIX one-time authorization-nonce reservation with raw signed
  review and authorization re-verification, `O_EXCL` creation, file and
  directory `fsync`, private owner/mode checks, canonical tamper-evident records,
  concurrent duplicate rejection, and no release API. No key, receipt,
  reservation root, production reservation, execution, result, or claim
  promotion is bundled.
- Fail-closed run-start dependency and live execution-environment re-verification
  with exact review/authorization/reservation cross-checks, CPU-only deterministic
  runtime observation, a short-lived operator-signed network-isolation
  attestation, secret-free logical argv/path identities, and atomic mode-0600
  environment-receipt persistence. No key, attestation, root, production
  receipt, kernel isolation, production runner start, execution, result, or
  claim promotion is bundled.
- Bounded CPU float64 validation runner with persisted environment-receipt and
  live-process re-verification, exact code/source/dependency/artifact binding,
  an atomic one-time runner-start marker, a 120-second evaluation budget, and a
  canonical in-memory observation retaining every success, expected failure,
  unexpected failure, and failed metric across the exact 27 cases and 59
  variants. The direct CLI remains closed and no production key, receipt, start,
  durable production result receipt, fitting authorization, or scientific
  promotion is bundled.
- Failure-inclusive result-receipt writer and verifier that re-verify the raw
  signed chain, live/persisted environment, durable runner-start marker, and
  exact bounded observation before one `O_EXCL`/`O_NOFOLLOW` mode-0600 canonical
  receipt is synchronized to a private caller root. Every failed case, variant,
  and metric remains present. Acceptance requires an out-of-band exact receipt
  hash and external revocation/supersession state; the receipt is unsigned,
  same-UID replacement resistance and independent result review remain external,
  and no production receipt or claim promotion is bundled.
- Exact-graph bounded PubChem CID 177/11199 reference-canonical tautomer
  selection, generated-hydrogen-only transfer, and a frozen failure-inclusive
  identity corpus without thermodynamic or scientific promotion.
- PEP 561 `py.typed`, focused Ruff/Pyright gates, reproducible-wheel checks, and
  SPDX 2.3 SBOM generation.

### Changed

- Repository-wide `O(N)` language was narrowed to the conditional bounded-degree
  short-range contract.
- Capability policy now separates implementation, internal execution,
  scientific validation, benchmark validation, customer enablement, and claim
  safety.
- Docking, physics, and benchmark public errors no longer expose raw exception
  text; private diagnostic content is represented by SHA-256 fingerprints.

### Scientific boundary

`0.2.0rc1` is an internal CPU reference release candidate. It does not establish
calibrated force-field accuracy, docking/ranking validity, MD ensemble validity,
free-energy accuracy, GPU parity, public benchmark performance, wetlab proof, or
customer product readiness.

## 0.1.0

Initial isolated Engine v2 wheel containing contract, sparse geometry, AI/math,
and fail-closed CPU reference surfaces.
