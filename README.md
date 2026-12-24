# Betelgeuze v0.5.0-beta — Fast Native Rust + Physics/NN-Residual Molecular Docking Engine (Public Beta, `claim_safe=False`)

[한국어 README](README.ko.md)

**Betelgeuze v0.5.0-beta** is a **Public Beta research prototype** for molecular docking combining a fast native-Rust search/scoring engine with an SE(3)-invariant 3D pairwise/multi-channel neural residual rescorer (`R3.5-MC-B0`). It is **not** a "Commercial 1.0" product, not a calibrated binding-affinity predictor, and makes **no** `claim_safe` / `calibrated` / `scientifically_validated` / `scientific_validity_green` / `product_qualified` claim. All scientific flags remain **`False`**.

**Benchmark evidence:** see [`BENCHMARK_CARD.md`](BENCHMARK_CARD.md) for full public-cohort tables, McNemar tests, rotor breakdown, speed, cold-start, and honest limitations. Headline public results:
- Drug-like pooled `N=398`: `R3.5-MC-B0` **253/398 (63.6%)** vs `smina --cpu 4` 229/398 (57.5%) — **+6.03%p**, McNemar p=0.0210.
- All 4 cohorts `N=485`: **273/485 (56.3%)** vs smina 248/485 (51.1%) — **+5.15%p**, p=0.0223; PB Chem-Valid 485/485 (100%).
- `N=200` tracking set: **114/200 (57.0%)** vs smina 108/200 (54.0%) — **+3.0%p**; PB Chem-Valid 196/200 (98.0%).
- One-shot untouched `Sealed-R4-Drug N=120`: **62/120 (51.67%)** vs smina **47/120 (39.17%)** — **+12.50%p**, p=0.00813; PB Chem-Valid 119/120 (99.17%); **4.04× faster** (5.549 s vs 22.438 s mean).
- Known loss: **`CASF-85` 45/85 (52.9%) vs smina 47/85 (55.3%) — −2.4%p** (reported honestly, not hidden).

## Zero-PyTorch inference runtime (v0.5.0-beta)

The production `v2 + Rust ILS + R3.5-MC-B0` inference path is **Zero-PyTorch**: `scorer_v2`, Rust ILS, the 23-feature R2 context, and the R3.5-MC-B0 ensemble run with **NumPy + Rust CPU only** and do **not** import `torch`.

- `python -c "import betelgeuze_app.cli, sys; assert 'torch' not in sys.modules"` succeeds.
- `betelgeuze doctor --json` and `betelgeuze-dock doctor --json` report honest `release_label="v0.5.0-beta"`, `product_status="public_beta"`, `claim_safe=False`, `engine_profile="v2+ils+r35"`.
- `torch==2.6.0` remains pinned in `requirements-package.txt` for packaging compatibility; optional `train` / `gpu` extras in `pyproject.toml` are for training/GPU experiments only, not required for docking inference.
- Numeric parity vs `v0.5.0-alpha` (`torch` path) on `1gpk`, `1h23`, `3ag9`: `max |Δscore| = 0.0`, `max |ΔR3.5 delta| = 0.0`, `max |Δcoordinates| = 0.0` (bit-exact in compared poses). `1gpk` single-docking cold-start median: **1149.78 ms** vs alpha **2633.03 ms** (5-run fresh subprocess).

## Quick start (Public Beta)

```bash
python3 -m pip install .
betelgeuze doctor --json
# flagship v0.5.0-beta profile (v2 + Rust ILS + R3.5-MC-B0, claim_safe=False)
betelgeuze dock --receptor receptor.pdb --ligand ligand.sdf --out-dir out \
  --preset beta-v0.5 --pocket '{"center": [0,0,0], "size": [20,20,20]}'
# installed-wheel + Zero-PyTorch doctor smoke
python3 scripts/build_commercial_package_smoke.py
```

Engine profiles:
- **`v2+ils+r35`** (`beta-v0.5` / `beta-r35`, default): `scorer_version="v2"`, `search_engine="ils"`, `ils_exhaustiveness=16`, `ils_n_polish=32`, `ils_grid_spacing=0.30`, `ils_thread_count=4`, `rescorer_r2_enabled=True`, `rescorer_r2_model="default"`, `rescorer_r3_model="r35"`.
- **`v1+halton`** (`legacy-v1`): historical `v1`/Halton compatibility path.

Surface entrypoints: `betelgeuze` CLI (`doctor`, `dock`, `prepare`, `report`, `benchmark`, `serve`), `betelgeuze-dock` product CLI (`doctor`, `dock`, `prepared-refine`, `prepared-jobs`), FastAPI slim API (`/api/v1/health`, docking jobs), and the 3D viewer (`viewer/index.html` + `commercial_bridge.js`). `claim_safe=False` and `v0.5.0-beta · Public Beta` are exposed in CLI doctor, API health/job metadata, and viewer badges.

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
