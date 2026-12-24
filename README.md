# Betelgeuze v0.8.1-beta — Fast Native Rust + Physics/NN-Residual Molecular Docking Engine (Public Beta, `claim_safe=False`)

[한국어 README](README.ko.md)

**Betelgeuze v0.8.1-beta** is a **Public Beta research prototype** for molecular docking combining a fast native-Rust search/scoring engine with an SE(3)-invariant 3D pairwise/multi-channel neural residual rescorer (`R3.5-MC-B0`). It is the Step8-P1 adversarial-fix release built on the `v0.8.0-beta`/`v0.7.1-beta`/`v0.7.0-beta` history; it is **not** a "Commercial 1.0" product, not a calibrated binding-affinity predictor, and makes **no** `claim_safe` / `calibrated` / `scientifically_validated` / `scientific_validity_green` / `product_qualified` claim. All scientific flags remain **`False`**.

**Benchmark evidence:** see [`BENCHMARK_CARD.md`](BENCHMARK_CARD.md) for full public-cohort tables, McNemar tests, rotor breakdown, speed, cold-start, and honest limitations. Headline public results:
- Drug-like pooled `N=398`: `R3.5-MC-B0` **253/398 (63.6%)** vs `smina --cpu 4` 229/398 (57.5%) — **+6.03%p**, McNemar p=0.0210.
- All 4 cohorts `N=485`: **273/485 (56.3%)** vs smina 248/485 (51.1%) — **+5.15%p**, p=0.0223; PB Chem-Valid 485/485 (100%).
- `N=200` tracking set: **114/200 (57.0%)** vs smina 108/200 (54.0%) — **+3.0%p**; PB Chem-Valid 196/200 (98.0%).
- One-shot untouched `Sealed-R4-Drug N=120`: **62/120 (51.67%)** vs smina **47/120 (39.17%)** — **+12.50%p**, p=0.00813; PB Chem-Valid 119/120 (99.17%); **4.04× faster** (5.549 s vs 22.438 s mean).
- Known loss: **`CASF-85` 45/85 (52.9%) vs smina 47/85 (55.3%) — −2.4%p** (reported honestly, not hidden).

## v0.8.1-beta Step8-P1 adversarial-fix scope (sealed evidence unchanged)

The `v0.8.1-beta` release fixes adversarial bugs found in `v0.8.0-beta` without changing sealed benchmark tables/numbers, model weights, or claim boundaries:

- **`post_relax` chemistry-preserving gate:** covalent bond-length/angle/ring/chirality restraints plus a strict post-step/final geometry + RDKit topology/sanitization/isomeric-stereo + steric-clash reject/rollback gate. External PoseBusters proof on deterministic 30 CASF-85 + 30 PB-Unseen-100 cases (60 total): **60/60 → 60/60 PB Chem-Valid, 0 regressions**, accepted 237 / rejected 63 (`rejected_chemistry_count=63`), deterministic 60/60, rankings/scores unchanged; the previous 100%-accept rubber stamp is eliminated. Report: `benchmarks/docking_search_v2/evidence/step8_p1_post_relax_pb_regression.json` + `.md` (fast `e=4/p=8` diagnostic budget, not comparable to sealed `e=16/p=32` tables; overhead ~1 s/case honestly reported).
- **pH-aware approximate-pKa `smiles_prep`:** `ph`/`prepare_ph` in `[0,14]` now actually branches deterministic uncalibrated pKa heuristic rules at requested pH (legacy policy id `ph74_heuristic` retained for compatibility; no fixed pH 7.4 or `|pH-7.4|` rejection). Regression: aspirin pH 2.0/7.4/12.0 → charge 0/−1/−1; ethylamine pH 2.0/7.4/12.0 → +1/+1/0; CLI `--ph` and API OpenAPI/error metadata aligned. pH heuristic remains uncalibrated research input preparation only, not a validated protonation/affinity claim.
- **Packaging/API/Docker honesty:** all `rdkit` pins unified to `rdkit==2022.9.5` across `requirements-package.txt` and `pyproject.toml` extras (isolated clean-venv `pip check`: `No broken requirements found`, torch absent); API OpenAPI/health/errors document grid-scoring-only `hip_batch` scope and pH-aware pH contract; `scripts/verify_product_docker_e2e.sh` builds the clean product image and proves live `/api/v1/docking/jobs` SMILES → `prepared_ligand.sdf`/`preparation.json`/`top_poses.sdf` download E2E.
- **HIP RPATH/clean tests + inverse metric correction:** `native/CMakeLists.txt` sets ROCm `BUILD_RPATH`/`INSTALL_RPATH` for `betelgeuze_engine` and standalone provider; committed HIP test harness discovers a provider library only via explicit `BETELGEUZE_HIP_PROVIDER_LIBRARY` (no implicit `/tmp` guessing) and passes with `LD_LIBRARY_PATH` unset (`5 passed, 2 skipped, 0 failed` plain; `7 passed` with explicit built library). `hip_speedup_vs_cpu_if_gt_1` fixed to `cpu_ms / hip_ms` (N=10/50/200: `0.0252 / 0.0581 / 0.0703`, all <1 — honest slower-than-CPU, no fake speedup; parity still `max |Δ|=1.78e-15`); arithmetic invariants unit-tested.
- **Phase 2 design:** `docs/adr/ADR-0001-persistent-receptor-grid-gpu-batch.md` specifies persistent receptor-grid GPU session + 1,000–10,000 VRAM-resident pose batch architecture, VRAM budget, C ABI, risks, and benchmark/acceptance plan (design only; grid-scoring scope only, fail-closed, claim flags false).

## v0.7.1-beta hotfix scope

The `v0.7.1-beta` hotfix is on top of `v0.7.0-beta` and keeps all sealed benchmark tables, numbers, limitations, and claim boundaries unchanged. It changes runtime packaging and reliability only:

- **Runtime `rdkit` dependency:** the product runtime now declares `rdkit` as a required chemistry/preparation dependency so runtime prep/scoring paths no longer rely on an absent package. This does not weaken the Zero-PyTorch runtime boundary.
- **Fixed API `httpx` requirement:** the API server requirement list now declares a valid `httpx` dependency, fixing the malformed API dependency entry so the slim tests/API environment installs cleanly.
- **Deterministic worker shutdown/recovery:** worker shutdown, lease release, and stale-lease recovery are ordered deterministically so concurrent shutdown/recovery cannot race or strand a running job; terminal state, lease release, and cleanup are deterministic.
- **`claim_safe_reason` scorer_v2 wording:** the pipeline `claim_safe_reason` text now accurately describes the uncalibrated `scorer_v2` chemistry-aware pose-ordering proxy score and explicitly states that it is not a calibrated or validated binding affinity (still `claim_safe=False`).
- **Zero-Torch CPU-Slim remains:** `torch` is never installed or imported in the CPU-Slim image or default runtime; `torch==2.6.0` remains isolated in `requirements-torch.txt` and optional `train`/`gpu` extras, never in `requirements-package.txt`.

## Step7 / v0.8.0-beta features (SMILES/pH preparation, viewer UX, real HIP gfx1030 report)

Step7 adds user-facing ligand SMILES preparation, a real ROCm/HIP gfx1030 build report, and a bounded VS enrichment diagnostic while keeping all sealed benchmark tables/numbers, model weights, and `claim_safe=False` / `calibrated=False` / `scientifically_validated=False` boundaries unchanged.

- **CLI SMILES + pH 7.4 heuristic:** `betelgeuze dock --receptor receptor.pdb --smiles "CC(=O)Oc1ccccc1C(=O)O" --out-dir out` accepts exactly one of `--ligand` or `--smiles`; `--ph` is bounded to `[0, 14]` (default `7.4`) and `--protonation-policy` is `ph74_heuristic` (default) or `off`. The CLI lazily calls `betelgeuze_engine_v2.io.smiles_prep.prepare_ligand_from_smiles(...)`, writes `prepared_ligand.sdf` under the output directory, passes that prepared path to the docking pipeline, and includes a `"preparation"` metadata block in printed JSON (status, `prepared_smiles`, `formal_charge`, rules applied, salt/tautomer/stereo warnings, claim flags `False`). Existing `--ligand` file behavior is unchanged, and `betelgeuze-dock dock` inherits the path.
- **pH heuristic caveat:** this is deterministic rule-based input preparation only — **uncalibrated**, not a validated protonation state or binding-affinity claim; `claim_safe=False`, `calibrated=False`, `scientifically_validated=False`.
- **API/viewer SMILES UX:** API requests can carry `ligand_smiles`, `prepare_ph=7.4`, and `protonation_policy` (instead of a ligand upload) and return `preparation` metadata; the viewer adds `dockingLigandSmiles`, the default-checked `dockingPreparePh74` toggle, `dockingSmilesPrepStatus`, and a built-in schematic `dockingSmiles2D` preview plus a `prepared_ligand.sdf` artifact link, while preserving file-upload mode and all earlier viewer controls/auth behavior.
- **Real ROCm 6.0.2 / gfx1030 HIP provider report:** built `betelgeuze_engine` + standalone `libbetelgeuze_hip_provider.so` with `BG_ENABLE_HIP=ON`, `BG_ENABLE_HIP_SAFE=ON`, `gfx1030` (RX 6900 XT), and pinned ROCm 6.0.2 device libraries. `hip_safe` and `hip_fast` match Rust CPU `scorer_v2` within `max |Δ| = 1.78e-15` (max relative `2.57e-16`, tolerance `1e-12`) across all eight score terms with exact repeated-run determinism; the batch ABI supports 200 ligand queries. On the synthetic N=10/50/200 throughput fixture, representative `hip_fast` medians were ~4–17 ms across sizes vs Rust CPU 4-thread ~0.1–1.0 ms (CPU/HIP speed ratio ~0.02–0.1×): the current HIP batch lane is **slower than optimized Rust CPU** on this small workload, and no speedup is claimed. Host-wide VRAM delta was ~200 MB in the report run; exact measured values are in the evidence file. CPU-only/default environments remain `backend_status="fail_closed_stub"` with no CPU fallback, while `betelgeuze doctor --json` reports `features.hip_batch.available=true` when `BETELGEUZE_HIP_PROVIDER_LIBRARY` points at the built provider library on a visible gfx1030. Full hardware/commands/parity/throughput/VRAM data: [`benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json`](benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json) (claim flags `False`).
- **P2 ablation §3c (reduced-budget diagnostic, NOT sealed-table comparable):** a 4-way `guided_seeds`/`post_relax` diagnostic (`e=4/p=8`, 272 cases on CASF-85, PB-Unseen-100, Source C-87; PB-120/Sealed-R3/Drug-like-398 not evaluated) is summarized in `BENCHMARK_CARD.md` §3c and `benchmarks/docking_search_v2/evidence/wave4_ablation_report.json`/`.md`. No option met `p<0.05` + PB Chem-Valid non-regression + reasonable benefit; `post_relax` regressed PB Chem-Valid top-1 (`64/85`, `74/100`, `82/87`) and `guided_seeds` was mixed/neutral, so both remain opt-in defaults off and are **not** promoted to default. Sealed tables/numbers above remain unchanged; all claim flags remain `False`.
- **VS enrichment diagnostic (bounded LIT-PCBA; conditional, NOT sealed-table or full-library comparable):** deterministic 5-target subset (ESR1_ago 13 actives/100 decoys, ESR1_ant 100/100, MTORC1 97/100, PPARG 27/100, TP53 79/100; pooled `N=816` = 316 actives + 500 decoys; all actives retained, deterministic first 100 decoys/target, inflating prevalence to 38.7% vs full LIT-PCBA). Fast screening budget (`ils_exhaustiveness=4, ils_n_polish=8, ils_mc_steps=0, ils_thread_count=1, refine=False, top_k=1, max_conformers=1`, `v2+ils+r35`) vs `smina` Vina (`exhaustiveness=4, num_modes=1, seed=7, cpu=4`), identical pH 7.4-heuristic prepared SDFs/receptors/pockets, 0 failures. Pooled Betelgeuze **EF1% 1.435 vs smina 1.722 (worse)**, EF5% `1.512 vs 1.134`, BEDROC(80.5) `0.600 vs 0.489`, ROC-AUC `0.603 vs 0.596`, PR-AUC `0.492 vs 0.457`, mean wall `2.107 vs 5.186 s/ligand` (~2.46× faster); per-target mixed (EF1% Betelgeuze/smina: ESR1_ago `4.346/0`, ESR1_ant `1.000/2.000`, MTORC1 `1.015/0`, PPARG `4.704/0`, TP53 `0.000/2.266`; BEDROC: `0.250/0.000`, `0.465/0.854`, `0.594/0.245`, `0.983/0.074`, `0.362/0.888`). Pooled raw-score concatenation is diagnostic only/uncalibrated; per-target tables are primary; no full-library, default, affinity, or product promotion. Reports: `benchmarks/docking_search_v2/evidence/vs_enrichment_report.json` + `.md` (`claim_safe=False`, `calibrated=False`, `scientifically_validated=False`).

## Zero-PyTorch inference runtime and CPU-Slim image (Wave 3/Wave 4)

The production `v2 + Rust ILS + R3.5-MC-B0` inference path is **Zero-PyTorch**: `scorer_v2`, Rust ILS, the 23-feature R2 context, and the R3.5-MC-B0 ensemble run with **NumPy + Rust CPU only** and do **not** import `torch`.

- `python -c "import betelgeuze_app.cli, sys; assert 'torch' not in sys.modules"` succeeds.
- `betelgeuze doctor --json` and `betelgeuze-dock doctor --json` report honest `release_label="v0.8.1-beta"`, `product_status="public_beta"`, `claim_safe=False`, `engine_profile="v2+ils+r35"`, plus `features` and top-level booleans for `guided_seeds`, `post_relax`, and `hip_batch`.
- The CPU-Slim product image (`Dockerfile.product`, multi-stage Rust builder + Python 3.10 runtime) installs `requirements-base.txt`/`requirements-api.txt`/`requirements-package.txt` with torch removed; `torch==2.6.0` is isolated in `requirements-torch.txt` and optional `train`/`gpu` extras, never installed in the CPU-Slim image.
- Numeric parity vs `v0.5.0-alpha` (`torch` path) on `1gpk`, `1h23`, `3ag9`: `max |Δscore| = 0.0`, `max |ΔR3.5 delta| = 0.0`, `max |Δcoordinates| = 0.0` (bit-exact in compared poses). `1gpk` single-docking cold-start median: **1149.78 ms** vs alpha **2633.03 ms** (5-run fresh subprocess).

## Quick start (Public Beta)

```bash
python3 -m pip install .
betelgeuze doctor --json
# flagship v0.8.1-beta profile (v2 + Rust ILS + R3.5-MC-B0, claim_safe=False)
betelgeuze dock --receptor receptor.pdb --ligand ligand.sdf --out-dir out \
  --preset beta-v0.5 --pocket '{"center": [0,0,0], "size": [20,20,20]}'
# SMILES + pH 7.4 heuristic preparation (uncalibrated research input)
betelgeuze dock --receptor receptor.pdb --smiles "CC(=O)Oc1ccccc1C(=O)O" \
  --out-dir out-smiles --preset beta-r35
# installed-wheel + Zero-PyTorch doctor smoke
python3 scripts/build_commercial_package_smoke.py
```

Engine profiles:
- **`v2+ils+r35`** (`beta-v0.5` / `beta-r35`, default): `scorer_version="v2"`, `search_engine="ils"`, `ils_exhaustiveness=16`, `ils_n_polish=32`, `ils_grid_spacing=0.30`, `ils_thread_count=4`, `rescorer_r2_enabled=True`, `rescorer_r2_model="default"`, `rescorer_r3_model="r35"`.
- **`v1+halton`** (`legacy-v1`): historical `v1`/Halton compatibility path.

Surface entrypoints: `betelgeuze` CLI (`doctor`, `dock`, `prepare`, `report`, `benchmark`, `serve`), `betelgeuze-dock` product CLI (`doctor`, `dock`, `prepared-refine`, `prepared-jobs`), FastAPI slim API (`/api/v1/health`, docking jobs), and the 3D viewer (`viewer/index.html` + `commercial_bridge.js`). `claim_safe=False` and `v0.8.1-beta · Public Beta` are exposed in CLI doctor, API health/job metadata, and viewer badges.

## Wave 4 opt-in features (uncalibrated research controls)

- **`guided_seeds`** (`--guided-seeds` CLI; API/batch option `guided_seeds=false` default): deterministic guided-anchor seed injection for the Rust ILS search via `betelgeuze_engine_v2.docking.guided_anchors`.
- **`post_relax`** (`--post-relax` CLI; API/batch option `post_relax=false` default): opt-in GBSA-proxy post-relaxation via `betelgeuze_engine_v2.physics.gb_numpy`. It is an **uncalibrated GBSA proxy**, not a calibrated binding free energy or affinity claim; requests fail closed when unavailable.
- **`hip_batch`** (API/batch option `hip_batch=false` default): opt-in HIP **ScorerV2 3D affinity-grid scoring batch provider only** (`betelgeuze_engine_v2.docking.hip_affinity_provider`; does not accelerate ILS docking search/conformer generation) for `hip_safe` binary64 and `hip_fast` multi-ligand score batch with `BG_ENABLE_HIP=ON`. CPU-only environments expose a fail-closed stub (`available=false`, `fail_closed=true`, `backend_status="fail_closed_stub"`) with **no CPU fallback**; `hip_batch=true` fails closed with HTTP 400 when unavailable.
- `/api/v1/health` and `betelgeuze doctor --json` expose structured `features` plus top-level `guided_seeds`/`post_relax`/`hip_batch` booleans; all feature claim flags remain `False`, and no new validated affinity claims are made.

## Honest limitations and risk disclosure

- **Not Commercial 1.0; not claim-safe.** No calibrated affinity/free-energy claim. Do not use as a validated predictor without independent validation; `claim_safe=False`, `calibrated=False`, `scientifically_validated=False`, `scientific_validity_green=False`, `product_qualified=False`.
- **CASF-85 regression:** −2.4%p vs smina (45/85 vs 47/85); see `BENCHMARK_CARD.md` §5 for failed-case decomposition.
- **PanDDA/XChem surface-fragment regime:** Source C (`2024–26 RCSB`, N=87) is ~23% for both methods; drug-like headline `N=398` excludes Source C.
- **Physics scope:** implicit/proxy protonation and partial-charge proxies; explicit metal-coordination chemistry, explicit water networks, and general cofactor chemistry are not first-class physical terms. PoseBusters chemical validity is not affinity accuracy.
- **No Glide/GNINA comparison:** only head-to-head against open-source `smina` (Vina) on listed public cohorts; no commercial-suite parity/superiority claim.
- **Sealed-R4-Drug disclosure:** PDB IDs and ligand Tanimoto were disjoint, but protein sequence identity was not fully disjoint (67/120 ≥0.30 vs train; 107/120 ≥0.30 vs prior eval) — disclosed in `BENCHMARK_CARD.md` §5.
- **Legacy Engine v2 status (`docs/engine_v2_status.md`):** the historical 300 cases are contaminated development data; the fresh 128 internal provisional blind holdout have not been executed; the active refiner is v7; product promotion and public claim remain disabled. The V2 short-range geometry path has a **conditional bounded-degree** `O(N)` algorithmic contract when density, cutoff, neighbor/cell capacity, model width, and candidate budgets remain fixed; it is not evidence of measured end-to-end `O(N)` scaling. The independent engine package remains `betelgeuze-engine-v2`.

## Repository scope

Product packages shipped in the single wheel: `api`, `betelgeuze_app`, `betelgeuze_engine_v2`, `betelgeuze_product`, `config`, `viewer` (see `pyproject.toml` and `Dockerfile.product`). Local worktrees/scratch/build artifacts at repository root are intentionally untracked and ignored via `.gitignore`; they are not part of the wheel or product context. External docking binaries (`smina`/`vina`/`gnina`) are never invoked by product runtime code; they are benchmark comparators only.

The CPU-Slim product container serves the slim commercial API at `uvicorn api.commercial_app:app` with `/api/v1/health` and `/metrics`, and keeps `PRODUCT_API_AUTH_REQUIRED=0` / `PRODUCT_API_METRICS_ENABLED=1` defaults with no secrets baked in.
