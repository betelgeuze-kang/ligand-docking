# Step 11 Stage 2.2 W2 — Full 1,801-Candidate Structural, Crystallography & PoseBusters 0.3.1 Eligibility Audit

- **label:** `RESEARCH_DISCOVERY_ONLY_ZERO_TRAINING_NO_SEAL`; **status:** `FULL_1801_STRUCTURAL_CRYSTALLOGRAPHY_POSEBUSTERS_ELIGIBILITY_AUDIT_COMPLETE`
- **base_commit:** `32f19d174ea3eefb65732c202cf3fbb22bbdc752`; **branch:** `feat/step11-s22-w2-structural-pb-1801`
- **frozen manifest:** `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/frozen_population_1801_manifest.json` (sha256 `a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b`)
- **persistent detail:** `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_structural_pb_1801_detail.json` (sha256 `36fc6c11586f8509097ce6bf56e04f65568b64961aa3c855d6433d49d655de93`, 5918192 bytes; NOT committed)
- **committed evidence JSON:** 1186004 bytes (< 2 MiB), no raw sequences/coordinates
- **guards:** claim_flags all false; G4=`BLOCKED`, G6=`BLOCKED`, stage2_training_authorized=`false`, locked_v1_exists=`false`, vault_sealed=`false`, zero_torch=`true`, docking/inference/RMSD runs=0

## 1. Exact 1,801 funnel (denominator conservation)

| Stage | Count |
|---|---:|
| Frozen entries | 1801 |
| mmCIF download/readiness OK | 1801 |
| Download failed | 0 |
| Crystallography pass | 623 |
| Crystallography failed | 1178 |
| PoseBusters 0.3.1 checked | 623 |
| PoseBusters 0.3.1 pass (dock+redock) | 573 |
| PoseBusters 0.3.1 failed | 50 |

- Conservation: `1801 == download_failed + cryst_failed + pb_failed + pb_passed` → `1801 == 0 + 1178 + 50 + 573` (holds=`true`)
- Crystallography reject reasons: `{"altloc_present": 5, "ccd_atom_inventory_mismatch": 7, "covalent_struct_conn": 60, "heavy_atom_count_struct": 3, "ligand_instance_not_one": 710, "occupancy_not_one": 393}`
- PoseBusters status counts: `{"pass": 573, "reject": 50}`; reject reasons: `{"pb_failed": 43, "rdkit_sanitize_failed": 7}`

## 2. Per-year breakdown (2015–2026)

| Year | Entries | Download OK | Cryst pass (rate) | PB pass (rate) | Structural+PB rate |
|---:|---:|---:|---:|---:|---:|
| 2015 | 108 | 108 | 48 (44.44%) | 46 (42.59%) | 42.59% |
| 2016 | 94 | 94 | 46 (48.94%) | 40 (42.55%) | 42.55% |
| 2017 | 120 | 120 | 36 (30.00%) | 34 (28.33%) | 28.33% |
| 2018 | 83 | 83 | 25 (30.12%) | 21 (25.30%) | 25.30% |
| 2019 | 149 | 149 | 41 (27.52%) | 39 (26.17%) | 26.17% |
| 2020 | 168 | 168 | 47 (27.98%) | 41 (24.40%) | 24.40% |
| 2021 | 103 | 103 | 46 (44.66%) | 45 (43.69%) | 43.69% |
| 2022 | 103 | 103 | 42 (40.78%) | 35 (33.98%) | 33.98% |
| 2023 | 140 | 140 | 56 (40.00%) | 49 (35.00%) | 35.00% |
| 2024 | 192 | 192 | 61 (31.77%) | 60 (31.25%) | 31.25% |
| 2025 | 291 | 291 | 75 (25.77%) | 70 (24.05%) | 24.05% |
| 2026 | 250 | 250 | 100 (40.00%) | 93 (37.20%) | 37.20% |

## 3. Empirical calibration vs W1 / Stage 2.1 assumptions

- W1 assumed `p_struct=0.298929` and `p_pb|struct=0.922342` (product `27.571477%`).
- Observed structural pass rate over all 1,801: `0.345918934` (34.59%); PB pass rate given crystallography pass: `0.919743178` (91.97%); observed structural+PB rate: `0.31815658` (31.815658%).
- Delta vs W1 assumed 27.57% product: `0.042441808`; ratio `1.153933747`.
- Empirical within-cluster survival correlation `pair_weighted_rho = 0.4786709307733382` (vs Stage 2.1 historical `0.3352278514288797`, delta `0.14344307934445855`; entries=1801, passed=573, unordered_pairs=14788, p=0.394779550987287, joint=0.27021909656478227).

## 4. Preliminary cluster survival (479 clusters)

- Clusters with ≥1 PB-passing entry: **196**; clusters with 0: **283**; conservation `196 + 283 = 479` (holds=`true`).
- Multi-entry clusters: 211 (123 surviving); clusters surviving only via a non-first sorted entry: 57.
- Size histogram: `{"1": 268, "10": 3, "11": 7, "12": 4, "13": 3, "14": 1, "15": 4, "16": 2, "18": 1, "2": 61, "20": 2, "21": 1, "22": 1, "23": 2, "24": 1, "25": 1, "28": 2, "29": 1, "3": 39, "31": 2, "33": 1, "34": 1, "4": 28, "42": 1, "47": 1, "5": 15, "50": 1, "6": 7, "7": 8, "8": 6, "85": 1, "9": 3}`

## 5. Cross-check against historical Stage 1.1 / 1.4 outcomes

- `existing772` (147 overlap): structural agreement 147/147, PB agreement 147/147, chain/seqid/heavy-atom agreement 147/147.
- `representative39` (24 overlap): structural agreement 24/24, PB agreement 6/6.
- Historical structural-filter 2,800 overlap (483): agreement 483/483, mismatches 0.
- Historical PoseBusters 837 overlap (158): agreement 158/158, detail agreement 158, mismatches 0.
- All overlaps agree: `true`.

## 6. 3D crystal ligand-contacting chains (W3 hand-off)

- Extracted directly from deposited crystal mmCIF for all **573** PB-passing structures using heavy atoms only at `<= 5.0 Å` (zero minimization, zero docking, zero hydrogens added).
- Structures with >=1 contacting chain: 573; zero contacting chains: 0; total contacting chains: 658; total contact residue count: 9172; total contact atom pairs: 137677; invariants_ok=`true`.
- W3 hand-off data (persistent detail only): `contacting_chains` (auth/label chain, contact_residue_count, contact_atom_count, min_heavy_atom_distance_angstrom, seq_sha256, polymer_sequence, binding_site_sequence), `all_polymer_chains`, and `chosen_ligand` (ccd, canonical_smiles, inchikey).

## 7. Environment and resources

- python `3.10.12`, gemmi `0.7.5`, rdkit `2022.09.5`, posebusters `0.3.1`, numpy `1.26.4`, torch imported=`false`.
- wall time 799.132 s; HTTP workers cap 2; CPU workers cap 4.

## 8. Limitations

- Research-discovery eligibility audit only; no docking, model training/inference, RMSD evaluation, GPU jobs, torch, sealing or locked_v1 creation was performed.
- Crystallography + PoseBusters 0.3.1 crystal self-check is a necessary structural/format filter, not proof of pose quality, binding affinity, novelty or biological relevance.
- PoseBusters 0.3.1 was run with the frozen crystal protein/ligand-only dock and redock configs requiring 100% boolean checks pass; no relaxation of any boolean test was applied.
- Binding-chain attribution, 3D site/full-chain/LIT-PCBA leakage and final cluster recomputation are W3 hand-off steps; the clusters_with_ge1_pb_pass count is preliminary structural/PB survival before W3 binding-chain attribution and residual leakage filtering.
- All 1,801 entries were evaluated through multi-entry clusters; no cluster was dropped after testing only one representative.
- Persistent detail JSON contains crystal polymer sequences and binding-site strings for W3 and is stored only outside git; committed evidence contains no raw sequences or coordinates.

## Reproduction

```bash
python3 -B benchmarks/docking_search_v2/step11_stage2_2_structural_pb_audit.py
```
