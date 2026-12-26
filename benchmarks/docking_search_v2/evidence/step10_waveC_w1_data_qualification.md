# Step 10 Wave 10C Phase A — Data Qualification, License, Leakage & Fail-Closed Audit (G4)

- **Claim flags**: all `False` ({"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false})
- **Phase**: Phase A only — no model training, no weight/model edits, no sealed cohort scoring/evaluation
- **Base SHA / worker SHA**: `cb5696f42f94fa0f7bfac2c88fac033a999ac710` / `eed7a283e04fa0e0f19de6365dbed535c9ce8747`
- **G4 verdict**: **`BLOCKED`** (pass=False); fallback to `-e_v040` surrogate: **PROHIBITED**
- **Resources**: estimate CPU<=1T (cap 8T), RAM<=1.0 GiB (cap 12 GiB), disk growth<=5 MiB, GPU jobs=0; disk free 120.408 GiB (>=25 GiB)
- **Zero-Torch**: script imports no torch (`torch_imported_in_process=False`)

## Sources & licenses (local vs candidate-only)

| Source | Local? | Local records | URL | Version | License/redistribution/commercial status | Commercial training eligible |
|---|---:|---:|---|---|---|---:|
| CASF-2016 | True | 285 | http://www.pdbbind.org.cn/casf.php | CASF-2016 local archive (affinity file dated 2022-04-17; SDF data 2022-08-07; 285 core complexes / 22,777 pose | NOT_LOCALLY_DOCUMENTED: no license/terms file in local archive; PDBbind/CASF redistribution and commercial-use terms require external verification; bl | False |
| PDBbind_refined_general | False | 0 | http://www.pdbbind.org.cn/ | unknown/not locally present; must pin release (e.g., PDBbind v2020 refined/general index) before use | NOT_LOCALLY_DOCUMENTED; no local raw/index files or license text found; registration/academic/commercial terms must be reviewed; candidate-only | False |
| BindingDB | False | 0 | https://www.bindingdb.org/rwd/bind/chemsearch/marvin/Download.jsp | no raw local snapshot; local repo docs reference prior BindingDB_BindingDB_Articles_202609 archive (93,712 sou | MIXED/UNRESOLVED per local docs/public_assay_development.md: different curation sources carry different license identifiers and unresolved origins can | False |
| ChEMBL | False | 0 | https://www.ebi.ac.uk/chembl/ | no raw local SQLite snapshot; local repo docs document a prior ChEMBL 37 snapshot (10,321 target catalogue met | local docs declare ChEMBL CC-BY-SA-3.0 database licence (attribution/share-alike; no commercial legal determination made); commercial use requires leg | False |
| LIT-PCBA | True | 2675657 | https://doi.org/10.1021/acs.jcim.0c00155 | local archive labels CSV 2,675,657 rows across 15 targets; 10 targets materialized persistently; archive hash  | NOT_LOCALLY_DOCUMENTED: no license/terms file in local archive; public VS benchmark redistribution/commercial-use terms require external verification; | False |
| RCSB_PDB_structures | True | 285 | https://www.rcsb.org/ | CASF-2016 RCSB receptor cache 285/285 (25 local + 260 fetched in Wave 10B); LIT persistent 10 targets; local m | local manifests identify rcsb_pdb_cc0_public / rcsb-cc0 group; structure coordinates only, no experimental affinity; commercial/redistribution terms p | False |
| step4_r3_docking_training_pool | True | 4269 | internal local scratch (step4_r3); derived from public RCSB CC0 structures | step4_r3 manifest 4,269 cases (3,735 train / 534 cluster_val); 4,229 pair-cache complexes; 40 cases missing pa | derived structural data local provenance; no experimental affinity labels; R4 surrogate target -e_v040 is docking energy and prohibited as experimenta | False |

## Assay-type separation breakdown

- Total local continuous experimental affinity records: **285** (CASF-2016 only); typed Kd/Ki: **0**.
- CASF-2016 breakdown: Kd **0**, Ki **0**, IC50 **0**, unknown **285** (assay field absent).
- LIT-PCBA labels: total **2,675,657** rows across **15** targets, binary is_binder only, continuous affinity **0**, assay unknown **2675657**; materialized **10** targets.
- step4_r3 training history: **4269** manifest cases / **4229** pair-cache complexes; experimental affinity records **0** (surrogate `-e_v040` prohibited as qualification).
- PDBbind refined/general, BindingDB, ChEMBL raw datasets: **not locally present**; counts/fields reported `unavailable_not_local` (not guessed).
- Kd/Ki separation rule: separate assays; IC50 and unknown excluded; unseparated Kd/Ki pooling prohibited (`validate_affinity_assay_pool` raises).

## Experimental conditions, duplicates, censored values (CASF-2016 exact count table)

| Filter / exclusion reason | Count (non-exclusive) |
|---|---:|
| value_censored | 0 |
| value_nonfinite | 0 |
| value_missing | 0 |
| value_unparseable | 0 |
| value_not_numeric_total | 0 |
| assay_type_ic50 | 0 |
| assay_type_unknown_or_missing | 285 |
| assay_type_not_kd_ki | 285 |
| missing_condition_metadata | 285 |
| condition_out_of_range | 0 |
| condition_incomplete_total | 285 |
| duplicate_conflict_records | 0 |
| cohort_role_excluded | 285 |

- Sequential funnel: `{"after_assay_type_kd_ki": 0, "after_cohort_role_eligible_input_records": 0, "after_conditions_complete": 0, "after_duplicate_conflict_removed": 0, "after_value_numeric": 285, "eligible_aggregated_records": 0, "eligible_input_records": 0, "total_records": 285}`
- Value status: `{"censored": 0, "missing": 0, "nonfinite": 0, "numeric": 285, "unparseable": 0}`
- Metadata field availability: `{"buffer": {"missing": 285, "present": 0}, "pH": {"missing": 285, "present": 0}, "temp_c": {"missing": 285, "present": 0}}` (fields absent -> 285 missing by schema; exact not guessed)
- Duplicate groups detected: 0; conflicts: 0; replicate variance filter unavailable (no replicate metadata).
- CASF original vs yeon label discrepancy: 5 PDB IDs, max abs diff 2.201333; canonical audit uses `pdb_to_affinity.txt.original` sha `caa5306b6ada7f8e93d23bb4b525886820163a49ec810f00466cbac4f97e3ac8`.
- `pdb_to_affinity.txt` (canonical filename) contains 22777 rows all value 100.0 (not experimental affinity; not used for calibration).

## Sequence identity, ligand similarity & split policy

- Full-chain seq identity threshold: **< 0.30**; binding-site (<=5.0 A) threshold: **< 0.40**; ligand Morgan ECFP4 Tanimoto: **< 0.85**; exact InChIKey/SMILES equality rejects.
- Connected components at >=30% full-chain identity are indivisible; train/dev/calibration/eval/holdout split thresholds frozen in evidence; calibration disjoint from eval/holdout.
- Planned tool: **MMseqs2 release 15-6f452 (pin exact binary SHA-256 in Phase B run manifest)**; local alignment executables available: `{'mmseqs2': False, 'blastp': False, 'usearch': False, 'vsearch': False, 'foldseek': False}` -> sequence re-audit BLOCKED (existing R3.5 locked audit quoted: max eval seq id 0.299401, max Tanimoto 0.84, overlap 0).

## Zero-leakage ID/manifest overlap audit (no sealed evaluation)

| Cohort | Count | ID checksum (sorted newline sha256) |
|---|---:|---|
| CASF-2016 | 285 | `57dd9906a036a72e8c51e6adcd4061516f81ab1851c85ea4a6b398f68905362c` |
| CASF-85 | 85 | `244a5c8d3bc2a7c6e69de57b6c8a568fd43f5b6c1773ef6e05b44c5e2919103f` |
| PoseBusters-120 | 120 | `b0c860537fefcc2f7c7b83d2b51bf817609740b66fd1d4eb9889850b03475324` |
| PB-Unseen-100 | 100 | `51d9c2d6ee7f7cb60cfd159b8ccdccf79589c991185b7a3f6a5e9dd505c1f5d3` |
| Sealed-R3 | 180 | `5adf5147d74292008131e564923f398990eaa79b7c510df03b6f2bccb9477fcc` |
| Sealed-R4-Drug | 120 | `3ad8697adb4b29107fb2a69c3cf9bcd2b56a4246f2df147ff7838b1faaec4d4d` |
| LIT-PCBA-10targets | 10 | `7034266ca34ff3b7919dec61f5b867a0a08c34de31315eed8eed94cbee37f8fe` |
| R3.5-training-4229 | 4229 | `238ff895d8f70f19eb8af2991d12640ff8a95ee599ed362ec4fbdcae501d2e5f` |
| R3.5-training-manifest-4269 | 4269 | `0fd396695efafa3d74d15e77fbd61245bdd95d3efaa3ebc57042bb4b1620dbbe` |
| Sealed-R3-SourceC-87 | 87 | `0fea148439570d10c8a9cf61fd4c610071dc12d0864fbf5e301076ac601d71bc` |
| Sealed-R3-nonC-93 | 93 | `6e5d76253b8cd1327f65b0fabb5541ab6c274ad7465d708910d6de6a7603e2ec` |

- Nonzero intersections: `[{"a_subset_of_b": false, "b_subset_of_a": true, "cohort_a": "CASF-2016", "cohort_b": "CASF-85", "count": 85}, {"a_subset_of_b": false, "b_subset_of_a": true, "cohort_a": "Sealed-R3", "cohort_b": "Sealed-R3-SourceC-87", "count": 87}, {"a_subset_of_b": false, "b_subset_of_a": true, "cohort_a": "Sealed-R3", "cohort_b": "Sealed-R3-nonC-93", "count": 93}, {"a_subset_of_b": true, "b_subset_of_a": false, "cohort_a": "R3.5-training-4229", "cohort_b": "R3.5-training-manifest-4269", "count": 4229}]`
- Expected structural subsets only: CASF-85 ⊂ CASF-2016 (85); Source C-87 / nonC-93 = Sealed-R3 subsets; R3.5 pair-cache 4,229 ⊂ manifest 4,269. All required eval/sealed/LIT-PCBA intersections with training history (4,269 manifest / 4,229 pair-cache) are **0**; Sealed-R4-Drug vs CASF/Sealed-R3/PB/LIT/training **0**.
- Exact nonzero intersection ID lists and full pairwise matrix are in the JSON.
- Sealed-R4 access scope: Sealed-R4-Drug was read only from its manifest for PDB IDs/source metadata and hash; no model inference, scoring, pose evaluation, or outcome measurement was run in Phase A.
- Sealed-R5 local audit: `{"found": false, "impact": "G6 independent generalization = BLOCKED / NOT_RUN", "searched_paths": ["/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/sealed_r5_manifest.json", "/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/sealed_r5_manifest.json", "/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r5", "/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r5_manifest.json"], "status": "NOT_LOCALLY_AVAILABLE"}` -> G6 BLOCKED / NOT_RUN.

## Fail-closed policy & G4 verdict

- **G4 = BLOCKED**; pass=False; qualified records=0; surrogate fallback allowed=False.
- Blocking reasons:
  - no locally present commercial-clean non-CASF experimental affinity dataset (PDBbind refined/general, BindingDB, ChEMBL raw snapshots absent; PDBbind license not locally documented; BindingDB mixed curation/license; ChEMBL CC-BY-SA-3.0 legal review unresolved)
  - CASF-2016 local labels have no assay-type field: 285 unknown (0 Kd, 0 Ki, 0 IC50); cannot separate Kd/Ki and cannot pool; CASF-2016 is public benchmark excluded from calibration
  - CASF-2016 local labels lack pH/temp/buffer/replicate metadata (all 285 unknown/absent by schema)
  - no local sequence-alignment executable (MMseqs2/BLAST+/USEARCH/VSEARCH/Foldseek absent), so Phase B full-chain/binding-site identity re-audit cannot execute
  - LIT-PCBA labels are binary only with 0 continuous affinity records; step4_r3 training has 0 experimental affinity labels (surrogate -e_v040 prohibited)
- Phase B must not start automatically; required fixes:
  - acquire documented commercial-clean non-CASF experimental affinity dataset with redistribution/commercial-use clearance
  - obtain raw Kd/Ki-assay-type metadata and separate Kd/Ki; exclude IC50/unknown from calibration
  - obtain pH/temp/buffer/replicate/censor metadata and run deterministic duplicate/variance filter
  - provision pinned MMseqs2 and run full-chain/binding-site + ligand Tanimoto leakage audit
  - pre-register locked calibration/eval split with zero overlap and independent untouched cohort

## No model/weight edits proof

- rescorer JSON base/worker/current sha256: `0bb93e0512fcd0fa8f0b8f0457a65452902f913b48ecdf3f20977dc7621dabc8` / `0bb93e0512fcd0fa8f0b8f0457a65452902f913b48ecdf3f20977dc7621dabc8` / `0bb93e0512fcd0fa8f0b8f0457a65452902f913b48ecdf3f20977dc7621dabc8` -> unchanged=True
- rescorer Python base/worker/current sha256: `0923dff03ef2cd301d8d17aa5be08c694797360dd66b202e23772a37a40c73aa` / `0923dff03ef2cd301d8d17aa5be08c694797360dd66b202e23772a37a40c73aa` / `0923dff03ef2cd301d8d17aa5be08c694797360dd66b202e23772a37a40c73aa` -> unchanged=True
- git diff names base..worker for rescorer files: `[]`
