# Betelgeuze | Molecular docking

[한국어](README.ko.md) · [Quickstart](docs/QUICKSTART.md) · [Benchmark card](BENCHMARK_CARD.md) · [Changelog](CHANGELOG.md)

**v0.13.0-beta · Public Beta** — Generate protein–ligand poses in a specified pocket, rank them and inspect the resulting structures. The default CPU profile (`v2+ils+r35`) combines Rust iterated local search, physics-based scoring and the R3.5-MC-B0 neural residual model. CPU inference requires neither a GPU nor PyTorch.

> **Research use.** Scores support pose ranking. Experimental affinity, binding free energy and performance on independent targets remain unvalidated. The latest work on [main through #656](https://github.com/betelgeuze-kang/ligand-docking/pull/656) audits evaluation data. It does not change the released model or its weights.

## What you can run

| Task | Entry point | Scope |
|---|---|---|
| Prepare inputs and dock | `betelgeuze prepare`, `betelgeuze dock` | PDB receptor and SDF ligand or SMILES. SMILES preparation uses heuristic protonation. |
| Inspect results | `top_poses.sdf`, `betelgeuze report`, [3D viewer](viewer/index.html) | Review coordinates and scores. Chemical validity alone cannot establish pose accuracy. |
| Submit jobs or screen a library | `api.commercial_app`, [REST examples](docs/QUICKSTART.md) | Up to 100 ligands per standard batch. Opt in with `vs_streaming=true` for a 5,000-ligand request limit, checkpoint v2 and `vs_hits.csv`. |
| Try another rescorer | `--rescorer-model r4` | R4-PoseVS requires its weights. Treat `predicted_pKd` and `vs_rank_score` as uncalibrated research outputs. |

The [Phase A tests](benchmarks/docking_search_v2/evidence/step10_waveC_integrated_phaseA_scorecard.md) cover interruption, worker and server restart, and corrupted state. The API limit describes request validation. Long GPU runs at 5,000 ligands and repeated full batches remain untested.

## First CPU run

From the repository root on Linux x86-64, build the [CPU image](Dockerfile.product) with Docker. It builds the native Rust extension and installs the CLI together. For a Python environment, follow the [installation guide](docs/QUICKSTART.md) and check that the native extension is available.

```bash
docker build -f Dockerfile.product -t betelgeuze:cpu .
docker run --rm betelgeuze:cpu betelgeuze doctor --json
```

Check that `runtime_capabilities.rust_native_cpu.available` is `true`. A healthy API process alone is insufficient. The following example uses small test fixtures and a reduced search budget to check file output.

```bash
mkdir -p out
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD/tests/fixtures/prepared_peptide_v1:/inputs:ro" \
  -v "$PWD/out:/out" betelgeuze:cpu \
  betelgeuze dock --receptor /inputs/asg_heavy.pdb \
  --ligand /inputs/ethanol_explicit.sdf --out-dir /out \
  --pocket '{"center":[0,0,0],"size":[12,12,12]}' \
  --top-k 2 --conformers 2 \
  --ils-exhaustiveness 1 --ils-n-polish 2 --ils-thread-count 1
test -s out/top_poses.sdf
```

Expect JSON with `status=ok` and a nonempty `out/top_poses.sdf`. For your own system, replace both inputs and set the pocket center and dimensions in Å in the receptor coordinate frame. Remove the smoke-test search overrides for normal use.

## What the benchmarks show

**The pooled results do not establish superiority over smina.** The [Stage 1.5 reassessment](benchmarks/docking_search_v2/evidence/step11_stage1_5_r35_overlap_summary.md) compared evaluation binding chains with the 4,269-complex R3.5 training set. The table shows only `BB_OVERLAP_NOT_DETECTED`. Unresolved chain roles are separate. This screen cannot rule out shared pockets, scaffolds or model selection effects.

Top-1 success requires both PoseBusters validity and RMSD ≤ 2.0 Å. Each row compares paired outcomes with a two-sided exact McNemar test. The rows overlap.

| Cohort | R3.5-MC-B0 | smina --cpu 4 | Δ | p |
|---|---:|---:|---:|---:|
| Drug-like | 166/269 (61.71%) | 158/269 (58.74%) | +2.97%p | 0.403 |
| All four cohorts | 186/356 (52.25%) | 177/356 (49.72%) | +2.53%p | 0.374 |
| PB-Unseen-100 | 27/56 (48.21%) | 27/56 (48.21%) | 0.00%p | 1.000 |
| Sealed-R4-Drug | 40/77 (51.95%) | 30/77 (38.96%) | +12.99%p | 0.0213 |

The PB-Unseen-100 superiority claim was withdrawn. Sealed-R4-Drug is a historical reassessment. Its post-hoc result is exploratory (adjusted p = 0.10635 across five cohorts).

[Historical results before stratification](BENCHMARK_CARD.md) include drug-like N=398 at 253/398 (63.6%) and all cohorts N=485 at 273/485 (56.3%). The drug-like set excludes the 87 Source C fragment cases. On CASF-85 the engine trailed smina, 45/85 (52.9%) vs 47/85 (55.3%), −2.4%p. These comparisons do not establish parity with commercial software.

## Step 11 · Evaluation data and open decisions

| Evidence on main | Current interpretation |
|---|---|
| [G4 · BindingDB audit](benchmarks/docking_search_v2/evidence/step11_stage1_4_w1_g4_full_ccby_audit.md) | **BLOCKED.** The full CC BY audit projected 0 Kd and 2 Ki groups in the strict Tier A independent split, below the 200-group requirement. 3D binding-site coverage remains incomplete. |
| [Training set audit](benchmarks/docking_search_v2/evidence/step11_stage2_protocol_v2_summary.md) | The proposed P5b filter retains 3,413 of 4,269 complexes. Scaffold and local domain similarities remain. No zero-leakage certification or R4.1 retraining. |
| [G6 · Sealed-R5 protocol draft](docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md) | **BLOCKED.** One complex per independent binding-chain cluster. The minimum is 100 clusters and the target is 150. Counts alone cannot authorize sealing. No sealed R5 result exists. |
| [Stage 2.1 · Window extension](benchmarks/docking_search_v2/evidence/step11_stage2_1_option_a.md) | The 2015–2026 search through 2026-12-23 yielded 1,801 entries in 479 preliminary clusters. These are candidates for review. The projected yield is not a measured count of eligible clusters. |

**Under review outside main.** Structural checks, binding-chain assignment and exposure audits are in progress. Expanded sequence comparisons found matches missed by the initial screen. The preliminary 101-cluster count and projections based on it cannot support a minimum-size claim. A wider historical window also needs independent review.

`claim_safe=False` · `calibrated=False` · `scientifically_validated=False` · `scientific_validity_green=False` · `product_qualified=False`

## Runtime and development notes

- **CPU and GPU.** [Package dependencies](requirements-package.txt) keep PyTorch separate in [requirements-torch.txt](requirements-torch.txt). The optional `hip_batch` scoring provider (`hip_affinity_provider`, `hip_safe` / `hip_fast`, `BG_ENABLE_HIP=ON`) is fail-closed with no CPU fallback. This option batches grid scoring only. Check the [ROCm support matrix](docs/ROCM_SUPPORT_MATRIX.md) for hardware and kernel coverage.
- **Experimental options.** The [v0.7.0-beta history](CHANGELOG.md) covers `guided_seeds` and `post_relax`. Both default to off. The GBSA proxy is uncalibrated. Metal coordination, water networks and cofactors require case-specific review.
- **Operations.** The [API image](Dockerfile.product) defaults to authentication off. Configure authentication before exposing it beyond localhost. See the [operations runbook](docs/OPERATIONS_RUNBOOK.md) for recovery and artifacts.
- **Independent Engine v2.** The separate `betelgeuze-engine-v2` package has its own [status](docs/engine_v2_status.md) and [API policy](docs/engine_v2_public_api.md). Its short-range geometry has a conditional bounded-degree `O(N)` contract under fixed density, cutoff and capacity budgets. End-to-end scaling remains unproven. The historical 300 cases are contaminated development data. The fresh 128 holdout cases have not been executed. The active refiner is v7. Product promotion and public claims of validation remain disabled.
