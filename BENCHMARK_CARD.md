# Betelgeuze v0.13.0-beta — Fast Native Rust + Physics/NN-Residual Molecular Docking Engine (Public Beta, `claim_safe=False`)

> **Positioning:** `Betelgeuze v0.13.0-beta` is a fast native-Rust molecular docking engine combining physics-based surface-distance scoring (`scorer_v2`, B0) with an SE(3)-invariant 3D pairwise/multi-channel residual neural rescorer (`R3.5-MC-B0`) and opt-in uncalibrated dual-head `R4-PoseVS`. It is a **Public Beta research prototype** (Step10 Wave 10C **Phase A only** built on the `v0.12.0-beta`/`v0.11.0-beta`/`v0.10.0-beta`/`v0.9.5-beta`/`v0.9.0-beta`/`v0.8.1-beta`/`v0.8.0-beta`/`v0.7.1-beta`/`v0.7.0-beta` history), not a Commercial 1.0 product, not a calibrated binding-affinity predictor, and makes **no** `claim_safe` / `calibrated` / `scientifically_validated` / `scientific_validity_green` / `product_qualified` claim. Frozen evidence: `scratch/step4_r35_mc_pair_pose_report.md` and `scratch/step4_r4_gate/phase1_v050_gate_report.md`.

## Step 11 · Full pairwise correction

**Sealed-R5 remains blocked.** The 277-structure follow-up evaluated 639,850 pairs. The archived prescreen (101 clusters) and sample (40) were incomplete. Full legacy verification leaves **zero** eligible clusters. See the [v2.2 research protocol and correction](docs/protocols/SEALED_R5_PROTOCOL_V2_2.md). [Full 573-case replay](benchmarks/docking_search_v2/evidence/step11_stage2_4/REPORT.ko.md) yields 227 structures in 101 research clusters under v2.2, falling to 52 clusters under the broader domain screen. No docking results or product claims follow from this audit.

## Step 11 Stage 1.5 Official Benchmark Correction & Overlap-Stratified Disclosure (historical sealed tables preserved unchanged)

> **Critical scientific disclosure:** All historical sealed tables in Sections 1–2 below are preserved verbatim for provenance. However, the Step 11 Stage 1.4/1.5 RR7 binding-chain sequence-overlap audit (MMseqs2 full-chain ≥30% identity / ≥80% span coverage against the 4,269-complex `R3.5` training corpus) identified binding-chain overlap (`BB_OVERLAP`) in **191/815** unique evaluation PDBs under the primary partition (196/815 including 5 co-occurring `UNKNOWN_SEPARATE` cases; 13 `UNKNOWN_SEPARATE`, 611 `BB_OVERLAP_NOT_DETECTED`). **Overall statistical superiority of `R3.5-MC-B0` over `smina` is NOT established in the pooled overlap-not-detected strata.** The prior `PB-Unseen-100` superiority claim on independent unseen targets is **withdrawn** (27/56 vs 27/56, `0.00%p`, `p=1.000`).

### Pooled overlap-stratified re-aggregation (`PB-Valid & <= 2.0 Å`, exact two-sided McNemar)

| Pool | Stratum | N | `R3.5-MC-B0` | `smina --cpu 4` | Delta | Discordant (BG/SM) | Exact McNemar p | Interpretation |
|---|---|---:|---:|---:|---:|---:|---:|---|
| **Drug-like sealed** | Historical overall | 398 | 253 (63.57%) | 229 (57.54%) | +6.03%p | 62/38 | 0.0210 | Unstratified historical headline |
| **Drug-like sealed** | `BB_OVERLAP` | 122 | 82 (67.21%) | 66 (54.10%) | +13.11%p | 23/7 | 0.00522 | Binding-chain overlap detected |
| **Drug-like sealed** | **`BB_OVERLAP_NOT_DETECTED`** | **269** | **166 (61.71%)** | **158 (58.74%)** | **+2.97%p** | **39/31** | **0.403** | **Superiority not established** |
| **Drug-like sealed** | `UNKNOWN_SEPARATE` | 7 | 5 (71.43%) | 5 (71.43%) | 0.00%p | 0/0 | 1.000 | Unresolved chain role separated |
| **All 4 cohorts pooled** | Historical overall | 485 | 273 (56.29%) | 248 (51.13%) | +5.15%p | 68/43 | 0.0223 | Unstratified historical headline |
| **All 4 cohorts pooled** | `BB_OVERLAP` | 122 | 82 (67.21%) | 66 (54.10%) | +13.11%p | 23/7 | 0.00522 | Binding-chain overlap detected |
| **All 4 cohorts pooled** | **`BB_OVERLAP_NOT_DETECTED`** | **356** | **186 (52.25%)** | **177 (49.72%)** | **+2.53%p** | **45/36** | **0.374** | **Superiority not established** |
| **All 4 cohorts pooled** | `UNKNOWN_SEPARATE` | 7 | 5 (71.43%) | 5 (71.43%) | 0.00%p | 0/0 | 1.000 | Unresolved chain role separated |

### Per-cohort `BB_OVERLAP_NOT_DETECTED` breakdown (`PB-Valid & <= 2.0 Å`)

| Cohort | `BB_OVERLAP_NOT_DETECTED` N | `R3.5-MC-B0` | `smina --cpu 4` | Delta | Discordant (BG/SM) | Nominal McNemar p | Notes |
|---|---:|---:|---:|---:|---:|---:|---|
| `CASF-85` | 69 | 38 (55.07%) | 42 (60.87%) | −5.80%p | 7/11 | 0.481 | Negative point estimate vs smina |
| `PB-120` | 67 | 47 (70.15%) | 40 (59.70%) | +10.45%p | 15/8 | 0.210 | Non-significant |
| `PB-Unseen-100` | 56 | 27 (48.21%) | 27 (48.21%) | 0.00%p | 8/8 | 1.000 | Prior unseen-target advantage withdrawn |
| `Sealed-R3` | 164 | 74 (45.12%) | 68 (41.46%) | +3.66%p | 15/9 | 0.307 | Non-significant |
| `Sealed-R4-Drug` | 77 | 40 (51.95%) | 30 (38.96%) | +12.99%p | 13/3 | 0.0213* | Exploratory post-hoc result (*see caveat) |

- **\*Multiple-comparison & post-hoc caveat (`Sealed-R4-Drug`):** In `Sealed-R4-Drug`, the `+12.99%p` advantage on `BB_OVERLAP_NOT_DETECTED` (`N=77`, `40/77` vs `30/77`, closely tracking the overall `N=120` `+12.50%p`) has nominal exact two-sided McNemar `p=0.0213`. Because this arises from post-hoc stratification across 5 cohorts, illustrative family-wise Bonferroni/Holm adjustment across the 5 cohort tests yields `p_adj=0.10635` (`> 0.05`). It is reported as a positive **exploratory** finding requiring prospective re-verification on a newly frozen independent cohort (`Sealed-R5 Protocol v2`), not as confirmed statistical superiority.
- **Target-cluster correlation sensitivity (MMseqs2 30%-id / 80%-span sequence clusters, `seed=20261226`, `B=10000`):** Accounting for target correlation confirms that pooled superiority is not established and tempers single-cohort point estimates:
  - `Drug-like 398` `BB_OVERLAP_NOT_DETECTED` (`N=269`, `K=168` clusters): case-weighted cluster-bootstrap `95% CI [−3.76, +9.57]%p`; equal-weight cluster-macro `+2.12%p [−5.40, +9.62]%p`; deterministic 1-rep-per-cluster `100/168` vs `95/168` (`+2.98%p`, McNemar `p=0.5424`).
  - `All 4 cohorts` `BB_OVERLAP_NOT_DETECTED` (`N=356`, `K=186` clusters): case-weighted cluster-bootstrap `95% CI [−3.01, +7.81]%p`; cluster-macro `+1.88%p [−4.86, +8.49]%p`; 1-rep-per-cluster `106/186` vs `101/186` (`+2.69%p`, `p=0.5424`).
  - `Sealed-R4-Drug` `BB_OVERLAP_NOT_DETECTED` (`N=77`, `K=36` clusters): case-weighted cluster-bootstrap `+12.99%p [+1.56, +23.47]%p`, but equal-weight cluster-macro drops to `+9.10%p [−4.86, +23.06]%p` and deterministic 1-rep-per-cluster is `15/36` vs `13/36` (`+5.56%p`, `p=0.6875`).
  - `PB-Unseen-100` `BB_OVERLAP_NOT_DETECTED` (`N=56`, `K=49` clusters): cluster-macro `0.00%p [−16.33, +16.33]%p`; 1-rep-per-cluster `23/49` vs `23/49` (`0.00%p`, `p=1.0000`).
- **Scope of `BB_OVERLAP_NOT_DETECTED` (legacy alias `BB_CLEAN`):** This label guarantees only that no RR7 B-B span overlap was detected and that `UNKNOWN_SEPARATE` cases were isolated. It does **not** certify full protein-family independence, binding-site independence, chemical-scaffold independence, or independence of prior model selection. Furthermore, the 51% point-estimate drop in Drug-like pooled delta (`+6.03%p` → `+2.97%p`) must not be attributed wholly to causal training-leakage inflation without accounting for target-difficulty confounding (e.g., `smina` itself rises `+39.79%p` on overlapping `Sealed-R3` targets).
- **Missing raw predictions & governance status:** Per-case raw predictions for `CASF-2016` (`N=285`) and `LIT-PCBA` remain `RAW_PREDICTIONS_MISSING` and are not stratified or interpolated. Purged training-corpus audit (`P4_FULL_POLYMER_597`) retains `3,744/4,269` (`87.70%`) complexes and `1,509/1,603` (`94.14%`) MMseqs2 span clusters (`525/525` span train PDBs mapped, `0` unmapped train sequence hashes; separately `15` unknown-chain-role pairs out of `597` and `17` failed/unclassified structures; sufficient volume/diversity for future clean retraining, **not** zero-leakage certified). Unified `G6` post-2025 clean independent clusters reach at most **66** under a single policy (`Span B`) and **68** across the union of all 5 evaluated policies (vs target 150 under the currently audited structure pool and evaluated policies; **0** sealed `Sealed-R5` complexes; `G6 = BLOCKED`). `G4 = BLOCKED`; `Stage 2` retraining remains `NO-GO` until `Sealed-R5 Protocol v2` is preregistered and frozen; all five claim flags remain `False`.

## v0.13.0-beta Step10 Wave 10C Phase A diagnostic note (sealed evidence unchanged / NO training / NO sealed evaluation)

Wave 10C **Phase A only** adds checkpoint v2 integrity, API 5,000-limit/recovery
hardening, qualification/leakage audits, ROCm support matrix, docs and
separated supply-chain tooling. **No training (R4.1), no weight edits, no
sealed-cohort evaluation, no long 5k/10k GPU stress, no frozen-physics changes,
no claim promotion; `VS_STREAM_MAX_LIGANDS=5000` unchanged; existing sealed
tables/numbers untouched; all claim flags False.**

- Checkpoint v2 schema `betelgeuze.vs_streaming_checkpoint/2.0.0` with required
  receptor/ligand-manifest/pocket/engine-build/R4-weights/feature-schema hashes,
  `store_top_pose_coords`, fail-closed error codes, legacy v1 rejection, safe
  trailing-line recovery only, result_sha/coords verification; 7 negative tests
  pass; bounded GPU check under flock; R4 direct native streamer path Zero-Torch.
- API 5,001 rejected (HTTP 422/0 jobs), 5,000 unchanged; `.raw` sidecar binding;
  R1/R2/R3/R5/R6 recovery PASS, SQLite ok/WAL [0,0,0]; **R4 long GPU stress
  NOT_RUN (Phase B)**.
- Native/ROCm: cargo 37 pass; default-off 0.0; R4 parity `8.88e-16/3.55e-15`;
  actual probe RX 6900 XT `warpSize=32`, 6 kernels wavefront 32 (not 64),
  40 CUs, 15.98 GiB, ROCm 6.0.2; `docs/ROCM_SUPPORT_MATRIX.md`.
- Qualifications: **G4 = BLOCKED** (no commercial-clean non-CASF experimental
  affinity dataset; surrogate fallback prohibited); **G6 = BLOCKED / NOT_RUN**
  (Sealed-R4-Drug = `historical_holdout_reassessment`, no untouched Sealed-R5);
  zero-leakage ID overlaps 0; concrete split policy + Phase B 4-axis criteria.
- CI baseline & G5 remediation: both PR #651 `complete-engine-v2-suite`
  residual failures fixed (restored exact 2 frozen PR484 leaf workflows from
  `cabe01deb`; restored PR #303 eager native preload in
  `betelgeuze_engine_v2/__init__.py` with Zero-Torch preserved), readiness
  contract hardened (`doctor` rc=1/`healthy=False` and `/api/v1/health` HTTP
  503 `degraded`/`ready=False` on installed native `OSError`), and Checkpoint
  v2 core consolidated onto `vs_batch_streamer.py` as single source of truth.
- Docs: QUICKSTART, OPERATIONS_RUNBOOK, ROCM_SUPPORT_MATRIX; supply-chain audit
  script emits 5 artifacts (vulnerability scan NOT_RUN offline/no scanner).

Reports: `benchmarks/docking_search_v2/evidence/step10_waveC_*.{json,md}`.

## v0.12.0-beta Step10 Wave 10B diagnostic note (sealed evidence unchanged)

Wave 10B adds opt-in `R4-PoseVS` dual head, persistent archive, metal v2,
Flex-in-ILS PB fix, streamer/speed measurements, VS batch streaming API, CI
remediation and v0.12 images; **all sealed tables/numbers below are unchanged**
and all claim flags remain `False`. New Wave 10B diagnostics (NOT sealed
replacements):

- **R4-PoseVS (opt-in, default r35):** CASF-2016 scoring/ranking N=283/285
  Pearson r B0 `0.5059`/R3.5 `0.5708`/**R4 `0.5712`**/smina `0.5293`; local
  fast pose gate R4 vs R3.5: CASF-85 `36/82` vs `34/82`, Source C `23/87` vs
  `17/87`, Sealed-R3 nonC `48/93` vs `47/93`, Drug partial-175 `84/175
  (48.0%)` vs `81/175` (**>63.6% target NOT met**; PB-120/PB-Unseen 220/398
  unscored gap); LIT-PCBA `ESR1_ant` full 4,980 uncapped R4_VS EF1 `2.988`,
  EF5 `1.400`, BEDROC `0.048`, ROC `0.609`, PR `0.030`; 10 targets
  materialized, 9 others bounded subsets only. Rust real JSON parity max
  |Δ| `8.88e-16`/`3.55e-15`, tier/warning exact.
- **metal_coordination v2 N=31:** Top-1 `9→8/31`, Top-5 `16→19`, PB top-1
  `24→23`, all-pose `116/155` both, **3 PB regressions (zero-regression gate
  FAIL)**; metal term sum bounded `-42.294` vs Wave10A `-162.36`; keep opt-in
  experimental default off; default-off `max|Δ|=0.0`.
- **Flex-in-ILS:** root-cause fix (`FlexChemGuard`+MMFF cleanup) achieves PB
  **10/10 top-1 & 50/50 poses** on 10 severe cases (geometry bond
  `1.71e-14 Å`/angle `1.42e-12°`/chirality `8.88e-16 Å³`, Top-1 0/10, RMSD
  med 6.818 vs rigid 7.516); N=15 cohort rigid Top1 2/15/RMSD 4.573/PB
  15/15&75/75 vs Flex Top1 2/15/Top3 5/15/RMSD 5.572/PB 15/15&70/75.
- **Speed/streaming:** clean reconstructed N50/N200 flagship 5.94×/6.40×
  (fast 2.07×/4.35×), async overlap bit-identical but slower (4.16/4.35/1.13/
  1.10×) — **>=10× target NOT reached**; dataset differs from Wave10A ref.
  1,000-ligand VS streaming checkpoint/resume identical; 10k streamer JSONL API.

Reports: `benchmarks/docking_search_v2/evidence/step10_waveB_*.{json,md}`.

## v0.11.0-beta Step10 Wave 10A diagnostic note (sealed evidence unchanged)

Wave 10A adds empirical baseline/audit evidence, Flex-in-ILS compact-rotamer
search, a 10k-case GPU VS streamer, real ROCm Docker GPU E2E, CI legacy
workflow remediation, and feature maturity metadata; **all sealed tables and
numbers below are unchanged**, all claim flags `False`. New Wave 10A
diagnostics (NOT sealed-table replacements):

- CASF-2016 local coverage N=25/285 receptors (285 labels/ligands; 260
  receptor PDB gap): docking power Top-1 B0 `11/25`, R3.5 `11/25`, smina
  `20/25`; scoring r `0.5596`/`0.4624`/`0.4556`.
- Uncapped LIT-PCBA ESR1_ant 4,980 ligands (100 actives/4,880 decoys):
  R3.5 EF1 `2.988`, EF5 `1.200`, BEDROC `0.048`, ROC `0.612`, PR `0.032`;
  paired smina subset N=200 prevalence 0.50 smina EF1 `2.000`, BEDROC
  `0.877` vs R3.5 paired BEDROC `0.749` (prevalence not conflated).
- Ranking-gap audit: Drug-like `81/398 (20.4%)`, CASF-85 `25/85 (29.4%)`,
  Source C `34/87 (39.1%)`.
- Metal-proximal N=32 (31 paired): Top-1 `9/31 -> 7/31` (p=.6875), PB
  top-1 `24/31 -> 25/31`, **3 PB regressions (zero-regression gate FAIL)**.
- Flex-in-ILS 10-case: rigid/wrapper/flex Top-1 `0/10` all; RMSD med
  `7.516/7.573 -> 5.971 Å`; **PB target 10/10 & 50/50 NOT met** (raw
  1/10, 10/50; restrained-MMFF 8/10, 28/50). Default-off `max|Δscore|=0.0`.
- Streamer 10k-case real GPU full `209.62 s`, resume identical; N=200
  polish phase BFGS `95.6%` (`4,434.9 ms`), ScorerV2 `99.5%` of exact eval.

Reports: `benchmarks/docking_search_v2/evidence/step10_waveA_*.{json,md}`.

## v0.10.0-beta Step9 Wave C diagnostic note (sealed evidence unchanged)

Wave C adds bounded binding-water v2, metal proximal strata, opt-in selective
flexible sidechains, API GPU-ILS single batch launch, ROCm kernel/grid/polish
optimizations, `Dockerfile.rocm`, and viewer physics metadata; **all sealed
tables/numbers below are unchanged**, all claim flags `False`. New Wave C
diagnostics (diagnostic only, not sealed table replacements):

- Water v2 12-case A/B: Top-1 `7/12 -> 6/12`, RMSD median/mean
  `1.925/4.107 -> 2.098/2.992 Å`, bridge sum bounded `-19.17` (Wave B
  `-426.66`), PB `12/12`/`60/60` both, 0 regressions; keep default off.
- Metal proximal strata: N=3 proximal Top-1 `0/3 -> 2/3`, RMSD median
  `3.652 -> 1.570 Å`, PB `3/3`/`15/15` both; remote N=19 `13/19 -> 12/19`,
  PB `19/19`/`95/95` both, 0 regressions.
- Flex sidechains 10-case rotamer-perturbed A/B: Top-1 `0/10` both, PB
  `10/10`/`50/50` both 0 regressions, geometry max bond `5.97e-14 Å`,
  default-off bit-exact `max|Δscore|=0.0`; keep default off.
- GPU-ILS clean speed (`cpu_avx2_ms / gpu_e2e_ms`): e64 single 10-case
  **3.677×** (Wave B 1.626×), flagship N50 **6.146×** (Wave B 1.478×),
  N200 **7.210×** (Wave B 1.742×; search `43.02 -> 11.29 s`, polish
  `24.24 -> 4.84 s`, grid `11.05/16.29 ms`), fast N50 **2.007×** / N200
  **4.285×**; parity grid `5.72e-6`, fixed-pose `<=5.15e-5`; accuracy
  CASF-85 `18/30` both, median RMSD `1.7295 -> 1.7243 Å`, PB `30/30` both;
  VRAM peak `1.84 GiB`. Honest limits: N200 grid 16.29 ms slightly over
  15 ms, polish 4.84 s slightly over 4 s, overall 8–20× not fully reached.

Reports: `benchmarks/docking_search_v2/evidence/step9_waveC_flex_water_ab.{json,md}`,
`step9_waveC_gpu_ils_speedup.{json,md}`.

## v0.9.5-beta Step9 Wave B diagnostic note (sealed evidence unchanged)

Wave B adds opt-in metal-coordination and binding-site-water physics, batch
receptor-grid cache reuse, Docker E2E hardening, and ROCm gfx1030 GPU-resident
ILS v1; **all sealed tables/numbers below are unchanged**, and all claim flags
remain `False`. New Wave B diagnostics (explicitly NOT sealed-table
replacements):

- `metal_coordination` (22-case CASF-85 metal subset): Top-1 `13/22` off →
  `14/22` on (+1, McNemar `p=1.0`), PB Chem-Valid `22/22` and all-pose
  `110/110` both, 0 regressions; keep opt-in default off.
- `keep_binding_waters` (12-case pocket-water subset): Top-1 `7/12` off →
  `5/12` on (`-2`, `p=0.625`), RMSD median `1.925 → 3.650 Å`, PB Chem-Valid
  `12/12` and `60/60` both, 0 regressions; keep opt-in default off.
- GPU-ILS (RX 6900 XT gfx1030) parity grid `max|ΔE|=5.72e-6`, fixed-pose
  energy `<=5.15e-5`; accuracy Top-1 `18/30` vs CPU AVX2 `18/30`, PB
  Chem-Valid `30/30` both; speed `cpu_avx2_ms/gpu_e2e_ms`: e64 single 10-case
  `1.626×`, flagship batch N50 `1.478×` / N200 `1.742×`, fast screening N50
  `0.471×` / N200 `1.099×`; peak VRAM `1.839 GiB`.

Reports: `benchmarks/docking_search_v2/evidence/step9_waveB_metal_water_ab.{json,md}`,
`step9_waveB_gpu_ils_rocm_report.{json,md}`.

## v0.9.0-beta Step9 Wave A diagnostic note (sealed evidence unchanged)

Wave A adds new diagnostics and runtime/UX features only; **all sealed tables
and numbers below are unchanged**, and all claim flags remain `False`.
New Wave A evidence (explicitly NOT replacements for the sealed
`e=16/p=32` tables above):

- **`guided_seeds` full flagship A/B (185/185):** CASF-85 + PB-Unseen-100,
  `A0` (default) vs `A1` (`guided_seeds=True`) both `45/85` and `55/100`
  Top-1 (`PB-Valid & RMSD <= 2.0 Å`), pooled `100/185` (54.1%) vs `100/185`,
  McNemar `p=1.0`; CASF-85 `-2.4%p` gap vs smina not closed
  (`p=0.8318`); mean wall overhead `~78 ms`. Keep opt-in default off.
- **Internal-coordinate `post_relax` (30 CASF-85 cases):** median Top-1
  max-atom displacement `0.0578 Å` (`>= 0.05 Å`), PB Chem-Valid
  `30/30 -> 30/30`, overhead mean `82.9 ms` (`<= 250 ms`), Top-1 success
  flat `15/30 -> 15/30`, RMSD median `1.987 -> 1.983 Å`; documented
  `experimental_deprecated`, default off.
- **CPU kernel speedup (two labelled workloads; `baseline_ms / optimized_ms`):**
  parity `max |Δscore| = 0.0`. (a) `fast_screening_mc30`
  (`e=8, mc_steps=30, n_polish=6`, grid-build/cache-dominated ~70.2%
  grid-build wall share): 10-case single `1.297×` portable / `1.386×` AVX2;
  50-ligand batch `5.207×` portable / `5.665×` AVX2 (phase grid/cache
  `1.443×`/`1.482×`, ILS `1.023×`/`1.217×`, polish `1.159×`/`1.236×`;
  fresh rerun confirms `1.299×`/`1.316×` single and `5.319×`/`5.399×` batch).
  (b) `flagship_e16_p32` (`e=16, mc_steps=0` auto/full, `n_polish=32`,
  4 threads; ILS-dominated 95.0% single / 83.7% batch baseline wall share):
  10-case single baseline `40924.53 ms` → portable `38168.79 ms` (`1.072×`;
  ILS `1.063×`, polish `1.139×`, grid `1.403×`) / AVX2 `32880.04 ms`
  (`1.245×`; ILS `1.239×`, polish `1.226×`, grid `1.473×`); 20-ligand
  `ESR1_ago` batch baseline `17680.11 ms` → portable `15185.01 ms` (`1.164×`;
  ILS `1.034×`, polish `1.116×`, grid-incl-cache `8.528×`) / AVX2
  `12920.63 ms` (`1.368×`; ILS `1.224×`, polish `1.211×`, grid-incl-cache
  `8.579×`). Flagship Top-1 diagnostic `5/10` all variants.

Reports: `benchmarks/docking_search_v2/evidence/step9_waveA_guided_e16_report.{json,md}`,
`step9_waveA_post_relax_internal.{json,md}`,
`step9_waveA_cpu_kernel_speedup.json`.

## v0.8.1-beta Step8-P1 adversarial-fix note (sealed evidence unchanged)

The `v0.8.1-beta` release changes **no** sealed benchmark table/number, model weight, sealed evaluation, or claim boundary. It fixes: (1) `post_relax` chemistry collapse — covalent bond/angle/ring/chirality restraints + strict RDKit/geometry/clash reject/rollback gate; external PoseBusters proof on deterministic 30 CASF-85 + 30 PB-Unseen-100 cases: **60/60 → 60/60 PB Chem-Valid, 0 regressions**, accepted 237/rejected 63 (`rejected_chemistry_count=63`), rankings/scores unchanged (`benchmarks/docking_search_v2/evidence/step8_p1_post_relax_pb_regression.json` + `.md`; fast `e=4/p=8` diagnostic budget, not comparable to sealed `e=16/p=32` tables); (2) silent fixed-pH7.4 `smiles_prep` — pH-aware approximate-pKa branching at requested pH `[0,14]` with legacy policy id `ph74_heuristic` retained, aspirin/ethylamine pH 2.0/7.4/12.0 regressions, CLI/API OpenAPI aligned (uncalibrated input prep only); (3) packaging/API honesty — `rdkit==2022.9.5` single pin across requirements-package + pyproject extras (`pip check` clean), `hip_batch` documented as grid-scoring-only scope, clean Docker E2E script; (4) HIP RPATH + explicit discovery + inverse throughput metric fixed to `cpu_ms/hip_ms` (N=10/50/200: `0.0252/0.0581/0.0703`, all <1, no speedup claimed; parity `1.78e-15` unchanged); (5) Phase 2 persistent receptor-grid GPU batch design ADR (`docs/adr/ADR-0001-persistent-receptor-grid-gpu-batch.md`, design only). All claim flags remain `False`; all historical tables below remain unchanged.

## v0.7.1-beta hotfix note (sealed evidence unchanged)

The `v0.7.1-beta` hotfix is on top of `v0.7.0-beta` and changes no benchmark table, number, model weight, sealed evaluation, or claim boundary. It updates runtime packaging and API reliability only: runtime `rdkit` dependency, corrected `httpx` API requirement, deterministic worker shutdown/recovery race fix, and `claim_safe_reason` `scorer_v2` wording. Zero-Torch CPU-Slim remains in force: `torch` is never installed or imported in the CPU-Slim product image; `torch==2.6.0` remains isolated in `requirements-torch.txt` and optional `train`/`gpu` extras. All tables below and `claim_safe=False` / `calibrated=False` / `scientifically_validated=False` remain unchanged.

## Step7 / v0.8.0-beta note (sealed evidence unchanged)

The `v0.8.0-beta` Step7 release adds SMILES/pH 7.4 heuristic ligand preparation in the CLI/API/viewer, a real ROCm 6.0.2/gfx1030 HIP provider report, and a bounded LIT-PCBA VS enrichment diagnostic. It changes **no** benchmark table, number, model weight, sealed evaluation, or claim boundary; `claim_safe=False`, `calibrated=False`, and `scientifically_validated=False` remain in force. The pH 7.4 heuristic is uncalibrated input preparation only, not a validated binding-affinity claim. Real `hip_safe`/`hip_fast` vs Rust CPU `scorer_v2` parity is within `max |Δ| = 1.78e-15` (<=`1e-12`, all eight terms), while the measured small-workload `hip_fast` batch lane is slower than Rust CPU 4-thread throughput (no speedup claimed); full honest results and limits are in `benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json`. The reduced-budget 4-way `guided_seeds`/`post_relax` diagnostic is summarized in §3c below (`benchmarks/docking_search_v2/evidence/wave4_ablation_report.json` + `.md`); both features remain opt-in defaults off. The conditional bounded-subset VS enrichment diagnostic is summarized in §3d below (`benchmarks/docking_search_v2/evidence/vs_enrichment_report.json` + `.md`); it is not comparable to full-library LIT-PCBA or the sealed tables above and promotes no claim.

## 1. Public benchmark summary (primary evidence)

Metric: `PB-Valid & <= 2.0 Å` (PoseBusters 0.3.1 chemical validity + symmetry-corrected heavy-atom RMSD <= 2.0 Å, ITT denominator; `smina --cpu 4` Mode A control). `R3.5-MC-B0` is the flagship physics + 3D NN-residual model; `B0` is `scorer_v2`; `4R-Linear` and `4R3-PairNN` are prior residual stages.

| Cohort | N | Best-Pol ≤2Å | `smina --cpu 4` | `B0` (`v0.3.1`) | `4R-Linear` (`v0.4.0`) | `4R3-PairNN` | **`R3.5-MC-B0`** | R3.5 vs smina | McNemar p (two-sided) | PB Chem-Valid (`R3.5`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Drug-like pooled (Source C excluded)** | **398** | **334 (83.9%)** | **229 (57.5%)** | **225 (56.5%)** | **233 (58.5%)** | **247 (62.1%)** | **253 (63.6%)** | **+24 (+6.03%p)** | **0.0210** | **398/398 (100%)** |
| All 4 cohorts pooled | **485** | 388 (80.0%) | 248 (51.1%) | 241 (49.7%) | 257 (53.0%) | 267 (55.1%) | **273 (56.3%)** | **+25 (+5.15%p)** | **0.0223** | **485/485 (100%)** |
| Sealed-R3 overall | 180 | 136 (75.6%) | 81 (45.0%) | 80 (44.4%) | 84 (46.7%) | 87 (48.3%) | 87 (48.3%) | +6 (+3.3%p) | 0.345 | 180/180 (100%) |
| └ Source A: unused PB | 41 | 38 (92.7%) | 27 (65.9%) | 25 (61.0%) | 27 (65.9%) | 31 (75.6%) | 30 (73.2%) | +3 (+7.3%p) | — | 41/41 (100%) |
| └ Source B: Astex-85 | 52 | 44 (84.6%) | 35 (67.3%) | 39 (75.0%) | 33 (63.5%) | 36 (69.2%) | 37 (71.2%) | +2 (+3.9%p) | — | 52/52 (100%) |
| └ Source C: 2024–26 RCSB / PanDDA–XChem | 87 | 54 (62.1%) | 19 (21.8%) | 16 (18.4%) | 24 (27.6%) | 20 (23.0%) | 20 (23.0%) | +1 (+1.2%p) | — | 87/87 (100%) |
| CASF-85 (unseen core) | 85 | 70 (82.4%) | 47 (55.3%) | 42 (49.4%) | 46 (54.1%) | 45 (52.9%) | 45 (52.9%) | **−2 (−2.4%p)** | 0.832 | 85/85 (100%) |
| PoseBusters-120 | 120 | 106 (88.3%) | 74 (61.7%) | 71 (59.2%) | 80 (66.7%) | 84 (70.0%) | **86 (71.7%)** | **+12 (+10.0%p)** | 0.050 | 120/120 (100%) |
| PB-Unseen-100 | 100 | 76 (76.0%) | 46 (46.0%) | 48 (48.0%) | 47 (47.0%) | 51 (51.0%) | **55 (55.0%)** | **+9 (+9.0%p)** | 0.136 | 100/100 (100%) |

### 1b. R3.5 vs prior stages

| Comparison | Cohort | Delta | p-value |
|---|---|---:|---:|
| `R3.5-MC-B0` vs `v0.4.0 4R-Linear` | Drug-like `N=398` | +20 (+5.03%p) | **0.0055** |
| `R3.5-MC-B0` vs `v0.4.0 4R-Linear` | All `N=485` | +16 (+3.30%p) | **0.0440** |
| `R3.5-MC-B0` vs `B0` (`v0.3.1`) | All `N=485` | +32 (+6.60%p) | **4.22e-05** |

## 2. Phase 1 verification (N=200 tracking set + untouched Sealed-R4-Drug)

Phase 1 gate report (`phase1_v050_gate_report.md`): **Gate 1A PASS (with caveat), Gate 1B PASS, Gate 1C PASS — 3/3 PASS**. No retraining, no weight edits, no seed shopping, no external docking binary in product runtime.

| Configuration | N=200 ITT `PB-Valid & <=2Å` | Sealed-R4-Drug `N=120` `PB-Valid & <=2Å` | Notes |
|---|---:|---:|---|
| `B0` (`scorer_v2`) | 105/200 (52.5%) | 54/120 (45.0%) | physics baseline |
| `4A-PhysOnly` | *not separately reported in Phase 1 final gate report* | *not separately reported in Phase 1 final gate report* | fixed physics coefficients |
| `4B-Linear` / `4R-Linear` | 104/200 (52.0%) | 61/120 (50.83%) | linear residual baseline |
| `4R3-PairNN` | *not separately reported in Phase 1 final gate report* | 61/120 (50.83%) | prior 3-seed pair NN |
| **`4B-Ranker` / `R3.5-MC-B0`** | **114/200 (57.0%)** | **62/120 (51.67%)** | **flagship 3-seed residual** |
| `Mode A smina --cpu 4` | 108/200 (54.0%) | 47/120 (39.17%) | external baseline |

- **N=200 ITT**: R3.5 `114/200 = 57.0%` vs smina `108/200 = 54.0%` (**+3.0%p**, McNemar `p=0.4177`), meets `≥57.0%` boundary; PB Chem-Valid `196/200 = 98.0%`; DIAG-50 `38/50 = 76.0%`, Holdout-50 `19/50 = 38.0%`, Holdout-100 `57/100 = 57.0%`.
- **Sealed-R4-Drug (single untouched one-shot, solo sequential 4-thread, N=120)**: R3.5 `62/120 = 51.67%` vs smina `47/120 = 39.17%` (**+12.50%p**, 22 R3.5-only vs 7 smina-only, exact two-sided McNemar **`p=0.00813`**); PB Chem-Valid `119/120 = 99.17%`; `tetrahedral_chirality` failures `0`; double-bond failures `0`; **4.04× faster** (mean wall `5.549 s` vs `22.438 s`; median `4.019 s` vs `13.167 s`); R3.5 MLP inference mean `29.20 ms`, total rescoring mean `101.28 ms`, max `176.72 ms`.
- Gate 1A caveat: `r2_skip` repulsion weight is slightly negative (3-member mean `-0.10985`); `[0.75, 0.80)` boundary ratio B0 `6/485 (1.24%)` → R3.5 `8/485 (1.65%)`, `+2 cases/+0.41%p`, Fisher `p=0.789` (non-significant); `<0.75` clashes `0/485`; PB Chem-Valid `485/485 = 100%`.

## 3. Speed, compute, and Zero-PyTorch runtime

- Sealed-R3 `N=180`, single sequential 4-thread: R3.5 pipeline mean/median wall `1.606 s / 0.919 s` vs smina `5.997 s / 2.754 s` (**3.73× faster**); MLP inference `20.3 ms` mean (pure NumPy CPU; GPU-vs-CPU max abs diff `7.51e-07`); total rescoring (`r2+r3`) `75.4 ms` mean, max `151.6 ms`.
- Production inference is **Zero-PyTorch**: `scorer_v2` + Rust ILS + `R3.5-MC-B0` run using NumPy + Rust CPU and do not import `torch`. The CPU-Slim product image installs `requirements-base.txt`/`requirements-api.txt`/`requirements-package.txt` with torch removed; `torch==2.6.0` is isolated in optional `requirements-torch.txt` and the `train`/`gpu` extras for training/GPU experiments only, never installed in the CPU-Slim image.
- Cold-start (fresh subprocess wall, 5-run median, 4-thread): `betelgeuze-dock --help` new `25.73 ms` vs alpha `1497.34 ms` (**58.2× faster**, Zero-PyTorch); `betelgeuze-dock doctor --json` new `417.61 ms` (alpha `betelgeuze-dock doctor` unsupported, rc=2; equivalent `betelgeuze doctor --json` `424.77 ms` vs alpha `1767.93 ms`, **4.16× faster**); `1gpk` single docking cold-start new `1149.78 ms` vs alpha `2633.03 ms` (**2.29× faster**).
- Numeric parity vs `v0.5.0-alpha` (`0b1fd3559`) on `1gpk`, `1h23`, `3ag9` (reduced ILS e=4/p=8/grid=0.40, 8 polished poses each): `max |ΔTop-1 score| = 0.0`, `max |ΔR3.5 delta| = 0.0`, `max |ΔTop-1 coordinates| = 0.0` (bit-exact in all compared poses).

## 3b. Opt-in Wave 4 features (v0.7.0-beta; uncalibrated research controls)

These features are opt-in (default off) and do not change any sealed benchmark table, numeric result, or scientific claim status above. All remain `claim_safe=False`, `calibrated=False`, `scientifically_validated=False`, `scientific_validity_green=False`, and `product_qualified=False`.

- **`guided_seeds`** (CLI `--guided-seeds`; API/batch option `guided_seeds=false` default): deterministically injects guided anchor seeds into the flagship Rust ILS search (`betelgeuze_engine_v2.docking.guided_anchors`). Availability is probed in `/api/v1/health` and `betelgeuze doctor --json` (`features.guided_seeds`). It is an opt-in search aid, not a new affinity model or validated claim.
- **`post_relax`** (CLI `--post-relax`; API/batch option `post_relax=false` default): optional GBSA-proxy post-relaxation using `betelgeuze_engine_v2.physics.gb_numpy`. The score is an **uncalibrated GBSA proxy** — not a binding free energy, affinity prediction, or calibrated energetic claim — and requests are rejected fail-closed when the pipeline/module support is unavailable.
- **`hip_batch`** (API/batch option `hip_batch=false` default): opt-in HIP batch provider (`betelgeuze_engine_v2.docking.hip_affinity_provider`) covering `hip_safe` binary64 and `hip_fast` multi-ligand batch execution built with `BG_ENABLE_HIP=ON`. CPU-only environments expose the fail-closed stub (`available=false`, `fail_closed=true`, `backend_status="fail_closed_stub"`); there is **no CPU fallback** for HIP batch, and `hip_batch=true` requests return HTTP 400 when unavailable. Availability and fail-closed status are exposed in `features.hip_batch`.
- Feature probes are defensive and zero-torch (no torch or heavy-module imports), and `/api/v1/health` plus `betelgeuze doctor --json` expose structured `features` (`guided_seeds`, `post_relax`, `hip_batch`) with top-level booleans next to the existing health/doctor fields.
- No new validated affinity claims are added. The `CASF-85` regression (`-2.4%p`), Source C (`2024–26 RCSB`/PanDDA-XChem) fragment-regime limitation (`~23%`), explicit metal/water/cofactor proxy constraints, and all disclosures in §5 remain unchanged.

## 3c. Reduced-budget 4-way A/B diagnostic (`guided_seeds` / `post_relax`; NOT comparable to sealed tables)

**Protocol / scope:** fast reduced diagnostic budget `ils_exhaustiveness=4, ils_n_polish=8, ils_mc_steps=0, ils_thread_count=4, refine=True, top_k=5, scorer_v2 + v2+ils+r35 (rescorer_r2 default + r3 r35)`, same fixed seed. Cohorts: `CASF-85` (`N=85`), `PB-Unseen-100` (`N=100`), `Source C-87` (`N=87`) — all `272` cases completed, `0` missing; `PB-120`/`SealedR3-all`/`Drug-like398` = `not_evaluated`. **These reduced-budget numbers are explicitly NOT comparable to the sealed e16/p32 tables above and do not replace them.** Metric: top-1 `PB-Valid & symmetry-corrected heavy-atom RMSD <= 2.0 Å`, plus Top-3/Top-5 any-of-k. Arms: `A0` baseline (both off), `A1` `guided_seeds`, `A2` `post_relax`, `A3` both. Source reports: `benchmarks/docking_search_v2/evidence/wave4_ablation_report.json` and `.md` (zero-spin; no product/claim promotion).

| Cohort (`N`) | Arm | Top-1 | Top-3 | Top-5 | PB Chem-Valid top-1 |
|---|---|---:|---:|---:|---:|
| CASF-85 (85) | A0 baseline | 33/85 (38.8%) | 40/85 | 48/85 | 85/85 (100%) |
| CASF-85 (85) | A1 guided | 39/85 (45.9%) | 53/85 | 56/85 | 85/85 (100%) |
| CASF-85 (85) | A2 post_relax | 28/85 (32.9%) | 36/85 | 44/85 | 64/85 (75.3%) |
| CASF-85 (85) | A3 both | 33/85 (38.8%) | 47/85 | 51/85 | 64/85 (75.3%) |
| PB-Unseen-100 | A0 baseline | 49/100 (49.0%) | 55/100 | 58/100 | 100/100 (100%) |
| PB-Unseen-100 | A1 guided | 49/100 (49.0%) | 57/100 | 60/100 | 100/100 (100%) |
| PB-Unseen-100 | A2 post_relax | 38/100 (38.0%) | 47/100 | 51/100 | 74/100 (74%) |
| PB-Unseen-100 | A3 both | 37/100 (37.0%) | 47/100 | 51/100 | 74/100 (74%) |
| Source C-87 | A0 baseline | 25/87 (28.7%) | 32/87 | 37/87 | 87/87 (100%) |
| Source C-87 | A1 guided | 20/87 (23.0%) | 30/87 | 34/87 | 87/87 (100%) |
| Source C-87 | A2 post_relax | 21/87 (24.1%) | 29/87 | 34/87 | 82/87 (94.3%) |
| Source C-87 | A3 both | 18/87 (20.7%) | 28/87 | 33/87 | 80/87 (92.0%) |

- **McNemar (two-sided):** CASF-85 A1 vs A0 `p=0.2101`, A2 vs A0 `p=0.0625`, A3 vs A0 `p=1.0`; A0 vs cached smina `47/85 p=0.01254`. PB-Unseen-100 A1 vs A0 `p=1.0`, A2 vs A0 `p=0.0009766`, A3 vs A0 `p=0.01690`; A0 vs smina `46/100 p=0.7201`. Source C-87 A1 vs A0 `p=0.1797`, A2 vs A0 `p=0.125`, A3 vs A0 `p=0.06543`; A0 vs smina `19/87 p=0.1094`.
- **Timing / relaxation:** CASF-85 A0/A1/A2/A3 mean wall `2.952/2.997/3.065/3.086 s`; guided-mean overhead `~114 ms` (A1) / `~101 ms` (A3); post_relax `~287 ms` (A2) / `~285 ms` (A3). `post_relax` accepted all relaxed poses (`425/0`, `500/0`, `435/0` for CASF-85/PB-Unseen-100/Source C-87), mean energy delta `-1.694/-1.730/-0.752`. PB validity preserved (`85/85`, `100/100`, `87/87`), but PB Chem-Valid top-1 regresses under coordinate-only relaxation (see table).
- **Offline GB proxy rerank diagnostic (post-hoc; never changes product):** top-1 CASF-85 `A0 21/85, A1 26, A2 14, A3 16`; PB-Unseen-100 `33, 37, 31, 25`; Source C-87 `25, 20, 15, 11`.
- **Honest conclusion (zero-spin):** no option meets `p<0.05` + PB Chem-Valid non-regression + reasonable benefit criteria. Keep both `guided_seeds` and `post_relax` **opt-in with defaults off; do NOT promote either to default**. `post_relax` coordinate-only relaxation shows PB Chem-Valid degradation (`74–75%` on CASF-85/PB-Unseen-100, `94.3%` Source C) and lower top-1 on the diagnostic budget; `guided_seeds` is mixed/neutral (CASF +6 nominal `p=0.21`, Source C -5 `p=0.18`, PB-Unseen 0 `p=1.0`). Sealed tables above are unchanged; all claim flags remain `False`.

## 3d. VS enrichment diagnostic (bounded LIT-PCBA; conditional, NOT comparable to sealed tables or full-library LIT-PCBA)

**Protocol / scope:** deterministic bounded 5-target LIT-PCBA subset (`ESR1_ago`: 13 actives/100 decoys; `ESR1_ant`: 100/100; `MTORC1`: 97/100; `PPARG`: 27/100; `TP53`: 79/100; pooled `N=816` = `316` actives + `500` decoys). All detected actives were retained; decoys are the deterministic first 100 per target from the provided bounded subset (`/tmp/lit_pcba_subset_400`). The decoy cap inflates active prevalence to **38.7%** relative to full LIT-PCBA; metrics are conditional on this bounded subset and fast screening budget and are **not comparable to full-library LIT-PCBA or the sealed e16/p32 tables above**. Engines: Betelgeuze flagship `v2+ils+r35` fast screening (`ils_exhaustiveness=4, ils_n_polish=8, ils_mc_steps=0, ils_thread_count=1, refine=False, top_k=1, max_conformers=1`, rescorer r2 default + r3 r35; top-1 `rescorer_r3_score` lower better) vs `smina.static` Vina (`--scoring vina --exhaustiveness 4 --num_modes 1 --seed 7 --cpu 4`; top-1 Vina affinity lower better), on identical prepared SDFs (W1 pH 7.4 heuristic/ETKDGv3/MMFF94s), receptors, and pocket boxes. All 816 cases scored for both engines (`0` failures/unscored). Source reports: `benchmarks/docking_search_v2/evidence/vs_enrichment_report.json` and `.md` (`claim_safe=False`, `calibrated=False`, `scientifically_validated=False`).

### Pooled (`N=816`, 316 actives / 500 decoys; raw-score concatenation, diagnostic only)

| Engine | EF1% | EF5% | BEDROC (α=80.5) | ROC-AUC | PR-AUC (AP) | Mean wall s/ligand | Scored/failed |
|---|---:|---:|---:|---:|---:|---:|---:|
| Betelgeuze (`v2+ils+r35`) | 1.435 | 1.512 | 0.600 | 0.603 | 0.492 | 2.107 | 816/0 |
| `smina` (Vina) | 1.722 | 1.134 | 0.489 | 0.596 | 0.457 | 5.186 | 816/0 |

**Honest result:** Betelgeuze leads on EF5%, BEDROC, ROC-AUC, and PR-AUC and is **~2.46× faster per ligand**, but pooled **EF1% is worse than `smina` (`1.435` vs `1.722`)**, and per-target behavior is mixed. No full-library or default-promotion enrichment superiority is claimed.

### Per-target key enrichment metrics

| Target (actives/decoys) | Betelgeuze EF1% | `smina` EF1% | Betelgeuze BEDROC | `smina` BEDROC |
|---|---:|---:|---:|---:|
| ESR1_ago (13/100) | 4.346 | 0.000 | 0.250 | 0.000 |
| ESR1_ant (100/100) | 1.000 | 2.000 | 0.465 | 0.854 |
| MTORC1 (97/100) | 1.015 | 0.000 | 0.594 | 0.245 |
| PPARG (27/100) | 4.704 | 0.000 | 0.983 | 0.074 |
| TP53 (79/100) | 0.000 | 2.266 | 0.362 | 0.888 |

- **Limits / zero-spin:** only 5 deterministic targets from the bounded local subset (not all 15 LIT-PCBA targets); decoy capping inflates prevalence; both engines use reduced fast screening budgets, not the sealed e16/p32 or smina exh8/modes9 configurations; pooled metrics concatenate raw top-1 scores across targets, which may not be calibrated across targets, so **per-target tables are the primary diagnostic** and pooled metrics are diagnostic only. Metric definitions: PR-AUC is average precision (step integral); deterministic ties broken by `ligand_id`; EF uses `ceil(N*1%)`/`ceil(N*5%)` with a minimum of one compound. Uncalibrated research prototype: no default/affinity/product claim promotion; all scientific claim flags remain `False`; sealed tables/numbers above are unchanged.

## 3e. Step 9 Wave A diagnostics (`v0.9.0-beta`; NOT sealed table replacements)

These Wave A diagnostics are run on the frozen flagship budget
(`e=16/p=32`, 4 threads, fixed seed, `v2+ils+r35`) and **do not alter or
replace any sealed table in this card**.

### 3e-1. `guided_seeds` A/B on full `CASF-85` (N=85) + `PB-Unseen-100` (N=100), 185/185

| Cohort | Config | Top-1 PB-Valid & <=2 Å | Top-3 | Top-5 | PB Chem-Valid top-1 | Top-1 RMSD med/mean (Å) |
|---|---|---:|---:|---:|---:|---:|
| CASF-85 | `A0` default | 45/85 (52.9%) | 56/85 | 62/85 | 85/85 | 1.943 / 2.873 |
| CASF-85 | `A1` guided_seeds | 45/85 (52.9%) | 56/85 | 62/85 | 85/85 | 1.943 / 2.796 |
| CASF-85 | `smina` (cached) | 47/85 (55.3%) | n/a | n/a | 85/85 | 1.807 / 3.010 |
| PB-Unseen-100 | `A0` default | 55/100 (55.0%) | 65/100 | 68/100 | 100/100 | 1.806 / 2.816 |
| PB-Unseen-100 | `A1` guided_seeds | 55/100 (55.0%) | 64/100 | 67/100 | 100/100 | 1.806 / 2.781 |
| PB-Unseen-100 | `smina` (cached) | 46/100 (46.0%) | n/a | n/a | 93/100 | 2.100 / 3.291 |
| Pooled-185 | `A0` default | 100/185 (54.1%) | 121/185 | 130/185 | 185/185 | 1.809 / 2.842 |
| Pooled-185 | `A1` guided_seeds | 100/185 (54.1%) | 120/185 | 129/185 | 185/185 | 1.814 / 2.788 |
| Pooled-185 | `smina` (cached) | 93/185 (50.3%) | n/a | n/a | 178/185 | 1.982 / 3.162 |

- Exact two-sided McNemar (Top-1): `A1 vs A0` `p=1.0` (pooled, 4 vs 4 discordant);
  `A1 vs smina` CASF-85 `p=0.831812`, PB-Unseen-100 `p=0.136046`, pooled
  `p=0.401062`. Mean wall overhead `A1-A0` pooled `0.078 s` (`guided_seeds`
  phase mean `67.8 ms` / median `63.2 ms`). **Decision:** gap not closed;
  keep opt-in default off. `claim_safe=False`.

### 3e-2. Internal-coordinate `post_relax` (30 CASF-85 cases)

- Non-No-Op displacement: median Top-1 max-atom `0.0578 Å`, median all-top-k
  max-atom `0.1028 Å` (gate `>= 0.05 Å` PASS); PB Chem-Valid `30/30 -> 30/30`
  top-1 and `150/150 -> 150/150` all poses (0 regressions); overhead mean
  `82.9 ms`, median `68.7 ms`, max `239.7 ms` (`<= 250 ms` PASS); Top-1
  success `15/30 -> 15/30`, Top-1 RMSD median `1.987 -> 1.983 Å` (mixed/tiny,
  no meaningful gain). **Decision:** documented `experimental_deprecated`,
  default off. `claim_safe=False`.

### 3e-3. CPU kernel parity and speed (diagnostic)

- 10-case parity vs frozen baseline (incl. `1gpk`, `1h23`, `3ag9`):
  `max |Δscore| = 0.0` for portable/AVX2 `f64` and exact `f64` polish at
  `f32`-selected poses. Prior `f32` search + `f64` polish diagnostic Top-1
  non-regression (n=10): baseline `3/10`, portable `f32` `5/10`, AVX2 `f32`
  `5/10`. New flagship e16/p32 diagnostic (n=10): Top-1 success `5/10` all
  variants (median RMSD `3.062`/`3.058`/`3.045 Å` for
  baseline/portable/AVX2); exact `f64` polish at f32-selected flagship poses
  `max |Δscore| = 0.0` vs baseline.
- **`fast_screening_mc30`** (`exhaustiveness=8, mc_steps=30, n_polish=6`,
  4 threads; ultra-fast screening workload, cache/grid-build-dominated:
  baseline grid-build wall share `70.2%`) — preserved Wave A numbers
  (`speedup = baseline_ms / optimized_ms`):

| Workload (`fast_screening_mc30`) | Baseline (SSE2/HashMap) | Optimized-Portable | Optimized-AVX2 |
|---|---:|---:|---:|
| 10-case single-ligand total of medians | 1741.102 ms | 1342.188 ms (**1.297×**) | 1256.178 ms (**1.386×**) |
| 50-ligand ESR1_ago same-receptor batch median | 6346.119 ms | 1218.786 ms (**5.207×**) | 1120.195 ms (**5.665×**) |

  Preserved phase breakdown (10-case total of medians; optimized grid/cache
  phase derived as wall − ILS − polish, includes cache init + wrapper
  overhead): baseline grid_build `1222.477 ms` (70.2% wall), ILS `342.419 ms`
  (19.7%), polish `185.574 ms` (10.7%); portable grid/cache `847.318 ms`
  (63.1%), ILS `334.727 ms` (24.9%), polish `160.143 ms` (11.9%); AVX2
  grid/cache `824.736 ms` (65.7%), ILS `281.351 ms` (22.4%), polish
  `150.091 ms` (11.9%). Phase speedups baseline/optimized: portable
  grid `1.443×`, ILS `1.023×`, polish `1.159×`; AVX2 grid `1.482×`, ILS
  `1.217×`, polish `1.236×`. Fresh rerun confirmation (committed
  `wave9_cpu_kernel_bench.py`, repeats=3): 10-case overall `1.299×`/`1.316×`;
  50-ligand batch median `6402.844 ms` → `1203.706 ms` (`5.319×`) /
  `1185.988 ms` (`5.399×`), cache hit 49/50.
- **`flagship_e16_p32`** (frozen flagship budget `exhaustiveness=16,
  mc_steps=0` auto/full, `n_polish=32`, 4 threads, seed 7, spacing 0.30,
  margin 3.0, `mc_bfgs_iters=30`, `polish_bfgs_iters=120`; ILS-dominated:
  baseline direct-native wall share 95.0% single / 83.7% batch) — NEW
  empirical run (repeats=3 median, wall includes grid/cache creation):

| Workload (`flagship_e16_p32`) | Variant | Wall total (10-case sum medians) / batch median | grid_build ms (wall share) | ILS ms (wall share) | polish ms (wall share) | Overall speedup (baseline/opt) | Phase speedup grid / ILS / polish |
|---|---|---:|---:|---:|---:|---:|---:|
| 10-case single-ligand | Baseline | 40924.53 ms | 1216.16 (3.0%) | 38896.25 (95.0%) | 802.02 (2.0%) | — | — |
| 10-case single-ligand | Optimized-Portable | 38168.79 ms | 866.81 (2.3%) | 36584.76 (95.8%) | 704.37 (1.8%) | **1.072×** | 1.403× / 1.063× / 1.139× |
| 10-case single-ligand | Optimized-AVX2 | 32880.04 ms | 825.86 (2.5%) | 31393.33 (95.5%) | 653.96 (2.0%) | **1.245×** | 1.473× / 1.239× / 1.226× |
| 20-ligand ESR1_ago batch | Baseline | 17680.11 ms | 2179.84 (12.3%) | 14797.09 (83.7%) | 682.51 (3.9%) | — | — |
| 20-ligand ESR1_ago batch | Optimized-Portable | 15185.01 ms | 255.62 (1.7%) | 14305.40 (94.2%) | 611.77 (4.0%) | **1.164×** | 8.528× / 1.034× / 1.116× |
| 20-ligand ESR1_ago batch | Optimized-AVX2 | 12920.63 ms | 254.08 (2.0%) | 12091.14 (93.6%) | 563.71 (4.4%) | **1.368×** | 8.579× / 1.224× / 1.211× |

  Notes: optimized grid phase includes `NativeReceptorGridCache` creation
  (prebuild_palette=False per single case; prebuild_palette=True once per
  same-receptor batch, cache init ~209 ms and 19/20 hits per repeat), so the
  batch grid phase speedup is cache reuse and is distinct from ILS. All
  variants were deterministic across repeats (bit-identical top-1 scores and
  coordinate SHA-256) and used sequential isolated processes with
  `thread_count=4`. Full settings, per-case breakdowns, wheel hashes,
  build_info/target_features and limitations are in
  `benchmarks/docking_search_v2/evidence/step9_waveA_cpu_kernel_speedup.json`
  (`summary.fast_screening_mc30`, `summary.flagship_e16_p32`). Sealed tables
  above remain unchanged; `claim_safe=False`.

## 3f. Step 9 Wave B diagnostics (`v0.9.5-beta`; NOT sealed table replacements)

### 3f-1. Opt-in metal coordination & binding-site water A/B (flagship e=16/p=32, thread4)

| Subset | Arm | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (Å) | Wall mean/med (s) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Metal N=22 (exhaustive raw-cache Zn/Mg/Fe/Ca) | `metal_coordination=False` | 13/22 (59.1%) | 16/22 | 16/22 | 22/22 | 110/110 | 1.533 / 2.040 | 2.359 / 1.471 |
| Metal N=22 | `metal_coordination=True` | 14/22 (63.6%) | 17/22 | 17/22 | 22/22 | 110/110 | 1.483 / 2.080 | 2.323 / 1.452 |
| Water N=12 (first 12 sorted raw-cache pocket-water cases) | `keep_binding_waters=False` | 7/12 (58.3%) | 8/12 | 8/12 | 12/12 | 60/60 | 1.925 / 4.107 | 8.408 / 4.341 |
| Water N=12 | `keep_binding_waters=True` | 5/12 (41.7%) | 6/12 | 6/12 | 12/12 | 60/60 | 3.650 / 4.566 | 7.900 / 4.742 |

- Metal: paired Top-1 delta `+1` (2 improvements/1 regression, exact McNemar
  `p=1.0`); top-1 metal–coordinating-atom min distance in 1.8–2.6 Å
  `4/15 (26.7%)` on vs `3/15 (20.0%)` off; PB Chem-Valid regressions `0`;
  default-off `1gpk`/`1h23`/`3ag9` `max|Δscore|=0.0`. **Verdict:** keep opt-in
  experimental default off.
- Water: paired Top-1 delta `-2` (1 improvement/3 regressions, `p=0.625`);
  median RMSD regression `1.925 → 3.650 Å`; PB Chem-Valid regressions `0`;
  preserved waters total `251` (median 14/case), bridge contacts in `11/12`
  cases, displacement in `2/12` (finite cap 12 kcal/mol per pair).
  **Verdict:** keep opt-in experimental default off (honest regression).
- Evidence: `benchmarks/docking_search_v2/evidence/step9_waveB_metal_water_ab.{json,md}`
  (all claim flags False; diagnostic only; not a calibrated force field).

### 3f-2. ROCm gfx1030 GPU-resident multi-ligand ILS v1 (RX 6900 XT)

- **Parity (oracle = Rust f32 3D grid evaluator):** grid smooth 1a30
  `max |ΔE| = 5.72e-6` kcal/mol (`<=1e-4`); synthetic `#5A` `rec_flags`
  bit3 metal/bit4 water `max |ΔE| = 9.54e-7` + exact flag round-trip;
  fixed-pose energy `max |ΔE| <= 5.15e-5` (`<=1e-3`); batch `num_ligands=1`
  equals single wrapper bit-identically; repeated search bit-identical;
  zero-torch.
- **Accuracy (CASF-85 first 30 sorted, flagship e=16/p=32 + CPU exact f64
  polish):** CPU AVX2 4-thread Top-1 `18/30 (60.0%)`, median symmetry RMSD
  `1.7295 Å`; GPU-ILS Top-1 `18/30 (60.0%)`, median RMSD `1.7243 Å`
  (mean RMSD `3.011 → 3.156 Å` slightly higher); external PoseBusters
  Chem-Valid `30/30` both, zero success/PB regressions.
- **Speed (`speedup = cpu_avx2_ms / gpu_e2e_ms`; control = Wave A
  Optimized-AVX2 4-thread; `gpu_e2e_ms` includes H2D + hip_grid_build +
  hip_ils_search_batch + D2H + CPU exact f64 polish):**

| Workload | Dataset / N | CPU AVX2 ms | GPU E2E ms | Speedup (cpu/gpu) |
|---|---|---:|---:|---:|
| `flagship` single high-exhaustiveness e=64 | 10-case cohort | 86,061.4 | 52,941.8 | **1.626×** (per-case median 1.321×) |
| `flagship_e16_p32` batch | ESR1_ago N=50 | 27,374.5 | 18,516.2 | **1.478×** |
| `flagship_e16_p32` batch | ESR1_ant N=200 | 117,961.1 | 67,728.1 | **1.742×** |
| `fast_screening_e4_p8` batch | ESR1_ago N=50 | 5,505.2 | 11,692.2 | **0.471×** (GPU slower) |
| `fast_screening_e4_p8` batch | ESR1_ant N=200 | 23,422.2 | 21,316.3 | **1.099×** |

- Occupancy: 904 WG / 80 CU = 11.3 WG/CU (N50), 3640 WG / 80 CU = 45.5 WG/CU
  (N200, one launch; blockDim=64). VRAM (rocm-smi polling): delta
  `0.238–0.491 GiB`, peak max `1.839 GiB` (`<=12.8 GiB`).
- **Honest limitations:** grid-build `<2 ms` target NOT met (`~1.3–47 ms`
  single-ligand, `~140–185 ms` 17-type batch grids; cold first-process overhead
  ~160 ms excluded by warmup); Pauli CSR host-built/uploaded; search uses f32
  cooperative geometry/BFGS + Rust FastInternalTable; CPU exact f64 polish is
  GIL-bound and dominant in N=200; 1 timed sample per workload/case; ESR1_ago
  prepared set has 113 SDFs so N=200 uses available local same-receptor
  ESR1_ant set (different dataset; N_breakeven estimates dataset-specific);
  grid-build and cache creation included E2E; ligand/receptor typing prep
  excluded both arms; single-ligand rigid/small cases can be CPU-faster.
- Evidence: `benchmarks/docking_search_v2/evidence/step9_waveB_gpu_ils_rocm_report.{json,md}`
  (all claim flags False).

## 3g. Step 9 Wave C diagnostics (`v0.10.0-beta`; NOT sealed table replacements)

### 3g-1. Water v2 + metal proximal strata + flex sidechains

| Subset / comparison | Arm | Top-1 | Top-1 RMSD med/mean (Å) | PB Chem-Valid top1 / all poses | Notes |
|---|---|---:|---:|---:|---|
| Water N=12 (same Wave B subset) | off | 7/12 (58.3%) | 1.925 / 4.107 | 12/12 / 60/60 | baseline |
| Water N=12 | `keep_binding_waters` v2 | 6/12 (50.0%) | 2.098 / 2.992 | 12/12 / 60/60 | 3 waters/case, bridge sum −19.17, displacement 0/12 |
| Metal proximal N=3 (`<=4.0 Å`) | off | 0/3 | 3.652 / 4.109 | 3/3 / 15/15 | 4gr0,4tmn,5tmn |
| Metal proximal N=3 | on | 2/3 (66.7%) | 1.570 / 1.758 | 3/3 / 15/15 | metal-coord med 2.163→2.305 Å, 1.8–2.6 Å 100% |
| Metal remote N=19 | off / on | 13/19 / 12/19 | 1.284/1.713 / 1.395/2.131 | 19/19 / 19/19 (95/95) | 0 PB regressions |
| Flex 10-case rotamer-perturbed | rigid / flex | 0/10 / 0/10 | 7.516/7.085 / 7.569/7.240 | 10/10 (50/50) both | max bond/angle/chiral dev 5.97e-14 Å / 3.89e-12° / 0.0 Å³; wall mean 10.018→12.887 s |

- Default-off water/metal/flex bit-exact gate on `1gpk`/`1h23`/`3ag9`:
  `max |Δscore| = 0.0`. All three features remain opt-in default off
  (uncalibrated geometric potentials); honest negative flex Top-1 and water
  −1 Top-1 reported.
- Evidence: `benchmarks/docking_search_v2/evidence/step9_waveC_flex_water_ab.{json,md}`.

### 3g-2. ROCm gfx1030 GPU-ILS optimized speed (Wave B vs Wave C, clean timing)

Control = Wave A/B Optimized-AVX2 4-thread (`x86-64-v3`), `speedup =
cpu_avx2_ms / gpu_e2e_ms`; GPU E2E includes H2D + grid build + batch search +
D2H + CPU exact f64 polish (Rayon `polish_basins_batch_parallel`). Wave B
figures from Wave B evidence; Wave C clean timings exclude `rocm-smi` polling
(polling inside timing slows ROCm kernels ~1.7×; separate VRAM probe run).

| Workload | CPU AVX2 ms | Wave B GPU ms (speedup) | Wave C GPU ms (speedup) | Wave C phase grid / search / polish ms |
|---|---:|---:|---:|---:|
| single high-e e64, 10 cases | 85,880 | 52,941.8 (1.626×) | 23,360 (**3.677×**) | grid 46.97 / search 21,330 / polish 722 |
| flagship e16/p32 N=50 ESR1_ago | 27,410 | 18,516.2 (1.478×) | 4,460 (**6.146×**) | 11.05 / 3,036 / 1,331 |
| flagship e16/p32 N=200 ESR1_ant | 117,730 | 67,728.1 (1.742×) | 16,330 (**7.210×**) | 16.29 / 11,292 / 4,843 |
| fast e4/p8 N=50 ESR1_ago | 5,460 | 11,692.2 (0.471×) | 2,720 (**2.007×**) | 11.13 / 2,370 / 335 |
| fast e4/p8 N=200 ESR1_ant | 23,290 | 21,316.3 (1.099×) | 5,440 (**4.285×**) | 15.93 / 4,002 / 1,400 |

- Parity (Rust f32 grid oracle): grid smooth 1a30 `max|ΔE|=5.72e-6`,
  synthetic `#5A` rec_flags bit3/bit4 <=1e-4 + flag roundtrip exact,
  fixed-pose `<=5.15e-5`, repeated runs & batch==single bit-identical,
  zero-torch. Accuracy CASF-85 first 30 flagship e16/p32 + exact CPU polish:
  CPU AVX2 `18/30` (60.0%), GPU-ILS `18/30` (60.0%), median RMSD
  `1.7295 -> 1.7243 Å`, PB Chem-Valid `30/30` both, 0 regressions.
- VRAM peak `1.84 GiB` (<=12.8 GiB). Honest limits: search target
  `43→<=8–12 s` MET (11.29 s), N50 grid target <=15 ms MET (11.05 ms), N200
  grid 16.29 ms slightly over, polish 4.84 s slightly over <=4 s target,
  overall 8–20× not fully reached (flagship 6.15×/7.21×; monitor-on Wave C
  reference 3.969×/4.384× vs Wave B). Reported as-is; all claim flags False.
- Evidence: `benchmarks/docking_search_v2/evidence/step9_waveC_gpu_ils_speedup.{json,md}`.

## 3h. Step 10 Wave 10A diagnostics (`v0.11.0-beta`; NOT sealed table replacements)

| Diagnostic | Result (honest, local coverage / gaps) |
|---|---|
| CASF-2016 local baseline | 25/285 receptors locally present (260 missing); docking Top-1 B0 `11/25`, R3.5 `11/25`, smina `20/25`; PB top-1 `24/25` each; scoring r `0.5596/0.4624/0.4556`; e4/p8 diagnostic |
| LIT-PCBA uncapped ESR1_ant | 4,980 ligands (100 actives/4,880 decoys, prevalence 0.02008), 4,979 scored; R3.5 EF1 `2.988`, EF5 `1.200`, BEDROC `0.048`, ROC `0.612`, PR `0.032`; paired smina N=200 prevalence 0.50 EF1 `2.000`, EF5 `1.600`, BEDROC `0.877`, ROC `0.661`, PR `0.662`; 14 targets gap |
| Ranking-gap audit | Drug-like `81/398 (20.4% all; 24.3% of Best-Pol<=2)`, CASF-85 `25/85 (29.4%; 35.7%)`, Source C `34/87 (39.1%; 63.0%)`; structural categories & R4-PoseVS recommendations in report |
| Metal-proximal N=32 (31 paired) | Top-1 `9/31 -> 7/31` (-2, p=.6875), Top-5 `16/31 -> 19/31`, PB top-1 `24/31 -> 25/31`, all-pose `116/155 -> 127/155`, **3 PB regressions (gate FAIL)**; metal dist median `2.384 -> 2.328 Å`, 1.8–2.6 Å `0.774 -> 0.968` |
| Flex-in-ILS 10-case | Top-1 `0/10` rigid/wrapper/flex; RMSD median `7.516/7.573 -> 5.971 Å`; geometry max bond `2.15e-14 Å`, angle `1.08e-12°`, chirality `2.22e-15 Å³`; **PB 1/10 top-1, 10/50 poses (target 10/10 & 50/50 NOT met)**; restrained-MMFF 8/10 top-1, 28/50 (RMSD 7.942 Å); default-off bit-exact `0.0` |
| GPU VS streamer / polish profile | 10k-case (one real CASF 3zdg complex repeated) full `209.62 s`, partial 2,560 `52.96 s` + resume `150.62 s` identical results; max WG 256, VRAM 0.948 GiB; N=200 polish BFGS `4,434.9 ms (95.6%)`, ScorerV2 `0.0708 ms/eval` 99.5% exact phase |

- ROCm Docker real clean build + GPU E2E 19/19 (`hip_ils` available gfx1030,
  auth 401/Bearer 200, 3-ligand 1CRN batch launch_count 1, fail-closed 400
  metal/flex, pip check clean, zero-torch); CPU Docker E2E 34/34; CI audit
  required 9 workflows/20 contexts diff 0; feature maturity metadata added.
- All claim flags remain `False`; no push.

## 3i. Step 10 Wave 10B diagnostics (`v0.12.0-beta`; NOT sealed table replacements)

| Diagnostic | Result (honest, local coverage/gaps) |
|---|---|
| R4-PoseVS opt-in | CASF-2016 N=283/285 r: B0 `0.5059`, R3.5 `0.5708`, R4 `0.5712`, smina `0.5293`; local fast pose gate CASF-85 `36/82` vs `34/82`, Source C `23/87` vs `17/87`, Drug partial-175 `84/175 (48.0%)` vs `81/175` (**>63.6% NOT met**), PB top1 100% on 262 ok; LIT-PCBA ESR1_ant full 4,980 R4_VS EF1 `2.988`, EF5 `1.400`, BEDROC `0.048`, ROC `0.609`, PR `0.030`; Rust parity max |Δ| `8.88e-16`/`3.55e-15`; default r35 unchanged |
| Persistent archive / N25 diagnosis | CASF-2016 receptors 285/285 (136 MB fetched); LIT-PCBA 10 targets 0.180 GiB (<3 GiB cap); N25 e4/p8 R3.5 11/25, e16/p32 14/25 vs smina 20/25; e16 7 search-pool + 4 ranking failures |
| metal_coordination v2 N31 | Top-1 `9→8/31`, Top-5 `16→19`, PB top-1 `24→23`, all-pose `116/155` both, **3 PB regressions (gate FAIL)**; metal term sum `-42.294` bounded; default-off `0.0`; keep opt-in default off |
| Flex-in-ILS | 10 severe cases PB **10/10 top-1 & 50/50 poses**, geometry bond `1.71e-14 Å`/angle `1.42e-12°`/chirality `8.88e-16 Å³`, Top-1 0/10, RMSD med `6.818` vs rigid `7.516`; N=15 cohort rigid Top1 2/15/Top3 3/15/RMSD `4.573`/PB 15/15&75/75 vs Flex Top1 2/15/Top3 5/15/RMSD `5.572`/PB 15/15&70/75 |
| Clean speed matrix (reconstructed dataset) | Flagship e16/p32 N50 `34,083→5,733 ms` 5.94×, N200 `117,949→18,422 ms` 6.40×; fast e4/p8 N50 2.07×, N200 4.35×; async overlap bit-identical but slower 4.16/4.35/1.13/1.10×; **>=10× NOT reached**; dataset differs from Wave10A ref (6.146/7.210/2.007/4.285×); N200 grid 11 ms/search 12,945/polish 5,438 |
| VS streaming API / CI / Docker | `/api/v1/docking/batches` `vs_streaming`/`top_percent`/`vs_resume`, `vs_hits.csv`+`enrichment_ready.json`; 1,000-ligand resume identical, WAL clean; PR#650 15 CI: 2 active fixes, 9 jobs/5 workflows retired dispatch, 4 jobs/3 hybrid PR-trust workflows kept active with legacy steps quarantined; required 9 workflows/20 contexts diff 0; Docker v0.12 labels/R4 present confirmed |

- All claim flags `False`; no push.

## 3j. Step 10 Wave 10C Phase A diagnostics (`v0.13.0-beta`; infrastructure only, sealed tables untouched)

| Item | Result (honest, Phase A only) |
|---|---|
| Checkpoint v2 / streamer | `betelgeuze.vs_streaming_checkpoint/2.0.0`; fail-closed version/signature/corrupted/duplicate errors; 7 negative tests pass; bounded GPU flock check 10 pass; no long stress |
| API 5,000 / recovery | 5,001 rejected 422/0 jobs, 5,000 unchanged; R1/R2/R3/R5/R6 pass, SQLite ok/WAL [0,0,0]; **R4 long GPU stress NOT_RUN (Phase B)** |
| Native/ROCm | cargo 37 pass; default-off 0.0; R4 parity `8.88e-16`/`3.55e-15`; actual `warpSize=32`, 6 kernels wavefront 32 (not assumed 64); ROCm 6.0.2/gfx1030 |
| Data qualification G4 / eval G6 | **G4 BLOCKED** (no commercial-clean non-CASF experimental affinity data; surrogate fallback prohibited); **G6 BLOCKED/NOT_RUN** (Sealed-R4-Drug historical reassessment; no untouched Sealed-R5) |
| CI baseline & G5 fix | Both PR #651 residual failures fixed (`test_exact_profile_manifest_and_contracts` 8/8, `test_installed_native_preload_oserror_is_fatal_and_not_retried` pass); `doctor` rc=1/`healthy=False` and `/api/v1/health` HTTP 503 on native `OSError`; Checkpoint v2 consolidated onto `vs_batch_streamer.py` |
| Docs/supply chain | QUICKSTART/OPERATIONS_RUNBOOK/ROCM_SUPPORT_MATRIX; 5 separated audit artifacts (vuln scan NOT_RUN offline/no scanner) |

- Phase A stop; all claim flags `False`; no training/weight edits/sealed eval.

## 4. Rotor-regime breakdown (validated `N=485` integrated table)

| Rotatable bonds (`n`) | Best-Pol ≤2Å | `smina --cpu 4` | `B0` | `4R-Linear` | `4R3-PairNN` | **`R3.5-MC-B0`** | R3.5 vs smina |
|---|---:|---:|---:|---:|---:|---:|---:|
| `0–2` (154) | 123 (79.9%) | 64 (41.6%) | 58 (37.7%) | 67 (43.5%) | **71 (46.1%)** | 68 (44.2%) | +2.6%p |
| `3–5` (159) | 130 (81.8%) | 84 (52.8%) | 90 (56.6%) | 93 (58.5%) | 96 (60.4%) | **99 (62.3%)** | **+9.5%p** |
| `6+` (172) | 135 (78.5%) | 100 (58.1%) | 93 (54.1%) | 97 (56.4%) | 100 (58.1%) | **106 (61.6%)** | **+3.5%p** |

## 5. Required honest limitations (zero-spin disclosure)

1. **`CASF-85` remains a loss vs smina — `-2.4%p`:** `R3.5-MC-B0` scores `45/85 (52.9%)` vs `smina --cpu 4` `47/85 (55.3%)` (`-2` cases, exact two-sided McNemar `p=0.832`). CASF-85 is not cherry-picked; this inferiority is reported as-is and is not hidden.
2. **PanDDA/XChem surface-fragment limitation (`~23%`):** The `2024–26 RCSB` Source C subset (`N=87`) is dominated by small surface fragments (median 14 heavy atoms, median 2 rotatable bonds); both methods perform poorly: `R3.5-MC-B0 20/87 (23.0%)` vs `smina 19/87 (21.8%)` (`+1.2%p`). Source C is ~48% of `Sealed-R3` (`N=180`), dragging `Sealed-R3` overall to `48.3%` vs smina `45.0%` (`p=0.345`). Drug-like Source A+B (`N=93`) is `72.0%` vs smina `66.7%` (`+5.3%p`); the `N=398` drug-like headline excludes Source C.
3. **Metal / explicit water / cofactor constraints:** The current product docking path uses implicit/proxy protonation and partial-charge proxies (`docking_protonation` / Gasteiger-style preparation); explicit metal-coordination chemistry, explicit water networks, and general cofactor chemistry are **not** modeled as first-class physical terms. Protein prep/cropping excludes or treats waters/cofactors through proxy roles; users must not assume metalloprotein or water-bridged pose fidelity. PoseBusters chemical validity is `100%` on the evaluated cohorts above (`398/398`, `485/485`; `196/200 = 98.0%` on N=200; `119/120 = 99.17%` on Sealed-R4-Drug), but validity is not affinity accuracy.
4. **Honest position vs commercial standards (Glide / GNINA):** This card reports only a direct head-to-head against open-source `smina` (Vina) with the public cohorts listed. **No Glide or GNINA comparison was run for this card, and no parity or superiority over Glide/GNINA (or any commercial docking suite) is claimed.** The validated signal is a modest public-benchmark improvement over `smina` on drug-like complexes (`+6.03%p` on `N=398`, McNemar `p=0.0210`; `+5.15%p` on `N=485`, `p=0.0223`), with a known `CASF-85` regression (`-2.4%p`) and poor fragment-regime performance (`~23%`). `R3.5-MC-B0` is a public-beta research model, not a commercial 1.0 product; `claim_safe=False`, `calibrated=False`, `scientifically_validated=False`, `scientific_validity_green=False`, and `product_qualified=False` remain in force.
5. **Sealed set reuse / overlap disclosure:** `Sealed-R3` was evaluated once in Round 3, then re-evaluated after the pipeline pose-index bug fix and Round 3.5 model; model training/early stopping/model selection used only `Cluster-Val` and never touched `Sealed-R3` or the three regression cohorts. `Sealed-R4-Drug` (`N=120`) was evaluated once (single untouched run) after model freeze; its PDB IDs and ligand Tanimoto were disjoint (max Morgan Tanimoto `0.846 < 0.85` vs train; max PDB overlap `0`), but protein sequence identity was not fully disjoint (67/120 `>=0.30` vs train, 107/120 `>=0.30` vs prior eval), which is disclosed rather than hidden. `R3.5-MC-B0` outputs are bounded residuals (`|ΔE| <= 5.5` saturation check `0/485`), but this does not constitute a calibrated free-energy claim.

---
*Beta evidence snapshot: `v0.13.0-beta` (sealed benchmark tables and numbers unchanged from `v0.7.0-beta`; Wave A, B, C, 10A, 10B and 10C Phase A diagnostics added separately), `claim_safe=False`. Do not promote to "Commercial 1.0" or replace sealed measurements with retuned values.*
