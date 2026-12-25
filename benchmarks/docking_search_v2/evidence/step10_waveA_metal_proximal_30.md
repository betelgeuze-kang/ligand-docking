# Step 10 Wave 10A — Active-Site Proximal Metal Cohort (<=4.0 A) A/B

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **selected/completed/paired**: `32` / `32` / `31`; failures `0`
- **sources**: CASF-2016 local `2` + raw RCSB public benchmark cache `30`; selection: Deterministic metal-proximal external cohort: (1) all locally available CASF-2016 complexes whose both crystal ligand and receptor structure exist locally and whose heavy-atom ligand-to-metal minimum distance <=4.0 A (found 2: 3dx1 Zn, 3f3e Na); (2) raw RCSB public docking benchmark cache PDBs (272 files, local .betelgeuze cache) satisfying: protein receptor cleaned to ATOM+metal HETATM; single organic non-water non-AA HETATM ligand residue with 8-70 heavy atoms, excluding common cofactors; at least one metal HETATM from a different residue within 4.0 A of ligand heavy atoms; deterministic ascending PDB ID order; first 30 candidates that pass RDKit ligand extraction/AddHs and pipeline scoring preparation. Total selected target N=32.
- **budget**: `{"ils_exhaustiveness": 4, "ils_grid_spacing": 0.3, "ils_mc_steps": 0, "ils_n_polish": 8, "ils_thread_count": 4, "refine": false, "rescorer_r2_enabled": false, "rescorer_r2_model": "default", "rescorer_r3_model": null, "scorer_version": "v2", "search_engine": "ils", "top_k": 5}` (reduced fast budget; NOT sealed-comparable)

| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Wall mean/med (s) | Top-1 metal dist median (A) | 1.8-2.6 A frac | metal_coord term sum | nonzero cases |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `metal_off` | 9/31 (29.0%) | 15/31 | 16/31 | 24/31 | 116/155 | 2.800 / 3.768 | 3.101 / 2.376 | 2.384 | 0.774 | 0.000 | 0/31 |
| `metal_on` | 7/31 (22.6%) | 15/31 | 19/31 | 25/31 | 127/155 | 4.446 / 4.076 | 2.904 / 2.337 | 2.328 | 0.968 | -162.363 | 30/31 |

- Paired Top-1 delta: `-2` (improvements `2`, regressions `4`, McNemar p=`0.6875`).
- PB Chem-Valid top-1 regressions: `3` `['rcsb_cache_1C3I', 'rcsb_cache_1CAQ', 'rcsb_cache_1D8M']`; zero-regressions gate = `False` (gate FAIL if false).
- Unpaired cases: `['rcsb_cache_2FOY']`; arm failures: `[{"arm": "metal_off", "case_id": "rcsb_cache_2FOY", "error": "ValidityDiagnosticError: unsupported_element: ligand atom 24 has unsupported element 'CU'"}, {"arm": "metal_on", "case_id": "rcsb_cache_2FOY", "error": "ValidityDiagnosticError: unsupported_element: ligand atom 24 has unsupported element 'CU'"}]`.
- PoseBusters failure-reason counts by arm: `{"metal_off": {"internal_energy": 10, "tetrahedral_chirality": 29}, "metal_on": {"internal_energy": 5, "tetrahedral_chirality": 23}}` (predominantly tetrahedral_chirality/internal_energy from PDB-derived ligand topology/chiral-tag ambiguity, indicating a ligand-extraction confound).
- Overlap with sealed cohorts: sealed_r3 `[]`, sealed_r4_drug `[]`, WaveB metal22 `[]`.
- All claim flags are False; metal_coordination stays opt-in default off; no scientific validation claim.
