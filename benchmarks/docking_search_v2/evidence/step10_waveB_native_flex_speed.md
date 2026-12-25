# Step 10 Wave 10B — Metal v2, Flex PB Fix, Async Streamer, R4 Kernel & Viewer

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **git HEAD**: `db67ff2c979b920daea4d801d3e7d7ca28320667` | generated `2026-12-25T17:55:42Z`

## Metal coordination v2
- {"status": "implemented in rust_engine_v2/src/scorer_v2.rs (early wheel includes it)", "constants": {"depth_kcal": 1.8, "opt_window_a": [1.95, 2.45], "cutoff_a": 2.8, "inner_wall_start_a": 1.75, "inner_wall_floor_a": 1.2, "inner_wall_depth_kcal": 12.0, "cap_per_metal_kcal": -2.0, "cap_total_kcal": -3.0, "directional_cos_penalty_range": [0.0, 0.8], "runtime_neighbor_cutoff_a": 2.05}, "formula": "window=w_up(1.75..1.95)*w_down(2.45..2.80); wall=12*w_up(1.75-r,0..0.55); raw_attr=-1.8*window*f_dir; per-metal sat=-2*tanh(-sum_attr/2); total sat=-3*tanh(-sum_metal_sat/3); total_metal_coord=sat_total+sum(wall); f_dir=prod_j(1-smoothstep_up(cos_theta_j,0,0.8)) for bonded heavy neighbors; f_dir=1 for isolated single-atom donor", "neighbor_source": "optional NativeScorerV2Context keyword lig_heavy_neighbor_indices (list per ligand heavy index of full ligand atom indices); if omitted Rust uses deterministic coordinate fallback <=2.05 A among ligand heavy atoms", "python_reference_note": "Python scorer_v2.py metal_coordination_pair_energy_and_deriv / python_reference_score_and_grad still old in base; w1 should mirror v2 for parity; affinity_grid.rs (not owned by w3) uses radial window/wall scalar pair only (no caps/directional) \u2014 direct exact scorer has caps/directional", "enabled_path_status": "Rust direct scorer caps/directional implemented; finite-gradient/default-off tests being added now"}
- default-off bit-exact 1gpk/1h23/3ag9 max|Δscore/terms/grad/ILS f64+f32| = 0.0
- Python scorer_v2.py reference (w1-owned) not edited by w3; w1 must mirror constants/formula for Python parity; Rust direct exact enforces caps+directional; affinity_grid.rs radial scalar uses new window/wall without caps/directional (not owned)

## Flex-in-ILS PB root cause & fix
- Root cause: Raw Wave10A Flex-in-ILS pose failed PB internal_steric_clash/internal_energy: ligand heavy 1-4/graph_dist>=4 pair at 2.414 A (<0.75*(vdw sum)=2.55 A) was only weakly guarded; 1-4 pairs use Pauli core guard at core_ratio*vdw (<PB 0.75 threshold), while graph_dist>=5 pair min 1.856 A remained; random torsion MC/BFGS optimized Vina score + weak internal terms; missing ligand internal nonbonded steric guard (1-4+), not bond geometry (bond diff 3.5e-15 A).
- Fix: Rust FlexChemGuard in ils_search.rs: covalent graph BFS from bonds; heavy pairs graph_dist>=4 with harmonic repulsion (k=100) below r_min=0.85*(vdw_i+vdw_j), C1, gradient projected; only in run_flex_ils_docking (default-off untouched). Python flex_sidechains.py adaptive restrained-MMFF94 cleanup candidate selection (k=10,20,40,80; template SDF optional) choosing lowest internal FF energy candidate that preserves protein clearance floor max(0.78,min(raw_clear-0.04,0.90)); default chemistry_cleanup False, opt-in for PB 10/10 audit.
- 10-case audit: rigid {"n": 10, "top1_success": 0, "top3_success": 0, "top1_pb": 9, "all_pb": 45, "all_pb_total": 50, "rmsd_median": 7.516424034397709, "rmsd_mean": 7.220254624130466, "wall_mean": 8.25242059040006}
- Flex-in-ILS {"n": 10, "top1_success": 0, "top3_success": 1, "top1_pb": 10, "all_pb": 50, "all_pb_total": 50, "rmsd_median": 6.817516866407409, "rmsd_mean": 7.7481185383811715, "wall_mean": 2.4218447826999183}
- PB 10/10 top-1 & 50/50 poses target met: True
- N>=15 cohort: NOT COMPLETED in this span due time/slot budget; honest gap.

## ScorerV2 optimization / async overlap / speed
- scorer_v2.rs main pair loop: defer inv_r division to compute_grad path (energy-only evals skip division); metal coordination moved to dedicated capped/directional path; default-off and gradient path bit-exact verified on 1gpk/1h23/3ag9 (0.0 diff all paths); 1e-12 parity test not separately benchmarked beyond default-off 0.0.
- vs_batch_streamer.py async_overlap=True + provider search_prepared_hip_ils/finalize_prepared_hip_ils split: GPU search batch k+1 overlaps CPU Rayon polish batch k; separate pre/post VRAM probes; deterministic results hash and output JSONL byte-identical to sequential verified (fake CPU test + real GPU RX 6900 XT test on 4 fixture cases; VRAM guard test).
- NOT RE-MEASURED in Wave10B due GPU slot/time budget; Wave 10A reference clean 7.21x N200 (11.29s search+4.84s polish+grid); >=10x target NOT established/achieved in this span — honest gap. Async overlap expected to reduce E2E by overlapping polish with next search chunk but multi-chunk N200 measurement remains required in Wave 10C.

## R4-PoseVS Rust kernel & viewer
- betelgeuze_engine_v2_native.score_r4_pose_vs_batch(weights, poses)
- parity: tests/unit/test_step10_waveB_w3_r4.py: NumPy reference parity <=1e-6 synthetic weights dict and JSON path; exact 5-key output; schema fail-closed; clamp/wall/confidence/warnings tested.
- real weights: NOT RUN: no real rescorer_r4_pose_vs.json weight artifact present in w3 workspace/base; w1 merge required for real-weight parity test — honest gap.
- viewer: index.html + commercial_bridge.js + style.css: VS ranking columns (Pose score, Predicted pKd, VS rank score, Confidence, Applicability warning), r4AffinityDisplay, flexBeforeAfterToggle/flexBeforeAfterPanel; textContent only, no innerHTML/localStorage, graceful absence; integration test added to tests/integration/test_commercial_viewer_ux.py; viewer + Wave10A tests passed.

## Tests & honest gaps
- {"new_wave10B": "meta/R4/async/streamer/rotamer/flex/default_off: 12+ passed; integration viewer + Wave10A tests 13 passed; cargo 37 passed 0 failed; ruff 0 errors", "existing_wave_shortfall": "Existing Wave B/C tests hardcode wiped /tmp/betelgeuze_casf85 manifest; not rerun/passed in this span (known environment gap)."}

- N>=15 apo/cross/perturbed-sidechain cohort not completed.
- Wave10B N50/N200 E2E speed matrix and async speedup not re-measured; >=10x not established.
- Real R4 weights parity not run (no weight JSON artifact); synthetic parity <=1e-6 passes.
- Python scorer_v2.py reference still old metal formula (w1-owned); affinity_grid radial lacks caps/directional.
- Full existing Wave B/C test suite blocked by wiped /tmp CASF manifest.

## Follow-up (coordinator merge 0c3c51426)

- R4 real JSON parity: max|Δpose_score|=8.882e-16, max|Δpredicted_pKd|=3.553e-15, max|Δvs_rank|=3.553e-15, tier_exact=True, warning_exact=True (32 realistic rows).
- Follow-up wheels: AVX2 `18ca586193fad602a72581dcf4026be8df2f66165270ccd89236b5d087ecd509`, portable `6239ec7d4cdebdb1490e22c8b30bf9593f356ce4b1309eb2016ca5fe6f60523f`; provider lib `515d54b0706306b8b901be6f387abc9548ee4cb475b7056d463f77eba2f4c7c1`.
- Clean speed matrix (reconstructed LIT-PCBA/1a30 dataset): {"flagship_e16_p32_N50": {"cpu_ms": 34083.4, "gpu_seq_ms": 5733.3, "speedup": 5.945, "async25_ms": 8198.2, "speedup_async25": 4.157, "async_eq": true}, "flagship_e16_p32_N200": {"cpu_ms": 117948.8, "gpu_seq_ms": 18422.2, "speedup": 6.403, "async25_ms": 27086.5, "speedup_async25": 4.355, "async_eq": true}, "fast_e4_p8_N50": {"cpu_ms": 7520.2, "gpu_seq_ms": 3632.4, "speedup": 2.07, "async25_ms": 6676.0, "speedup_async25": 1.126, "async_eq": true}, "fast_e4_p8_N200": {"cpu_ms": 25351.2, "gpu_seq_ms": 5829.6, "speedup": 4.349, "async25_ms": 22980.2, "speedup_async25": 1.103, "async_eq": true}}
- >=10x verdict: NOT reached; sequential single-batch best; async chunk25 bit-identical but slower.
- N=15 cohort: rigid {"n": 15, "top1_success": 2, "top3_success": 3, "top5_success": 4, "rmsd_median": 4.573323511252714, "rmsd_mean": 5.083202731978208, "top1_pb_chem_valid": 15, "all_pb": 75, "all_pb_total": 75, "wall_mean_sec": 1.823551254933409}; Flex-in-ILS {"n": 15, "top1_success": 2, "top3_success": 5, "top5_success": 6, "rmsd_median": 5.572433315642226, "rmsd_mean": 5.044288959685633, "top1_pb_chem_valid": 15, "all_pb": 70, "all_pb_total": 75, "wall_mean_sec": 1.0240786139998819}; geometry {"max_bond_length_deviation_angstrom": 1.3766765505351941e-14, "max_bond_angle_deviation_degrees": 5.115907697472721e-13, "max_chirality_signed_volume_deviation_angstrom3": 2.220446049250313e-15, "max_abs_chi_delta_deg": 179.48969402577404}
