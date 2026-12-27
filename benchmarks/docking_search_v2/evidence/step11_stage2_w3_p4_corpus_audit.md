# Step 11 Stage 2.0 W3 — P4 Clean Training Corpus Residual-Leakage Audit & P5 Candidate Purge Comparison

- **schema:** `betelgeuze.step11_stage2_w3_p4_corpus_audit/1.0.0`; **stage:** `STEP11_STAGE2_P4_CORPUS_RESIDUAL_LEAKAGE_AUDIT`
- **base_commit:** `c4e2d263c9d88db1d0509fb85e7424ba37f46f72`; **branch:** `feat/step11-s2-w3-p4-corpus-audit-and-doc`; **version:** `v0.13.0-beta`; **label:** `RESEARCH_DISCOVERY_ONLY_ZERO_TRAINING_NO_SEAL`
- **claim_flags:** all `False` (`claim_safe`, `calibrated`, `scientifically_validated`, `scientific_validity_green`, `product_qualified`)
- **guards:** `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`, `STAGE2_TRAINING_AUTHORIZED=false`, `locked_v1_exists=false`, `vault_sealed=false`; 0 network/mmCIF/docking/training/inference/RMSD/GPU/Torch; `MAX_MMSEQS_THREADS=2`

## 1. P4 Baseline Verification

- Total train complexes: **4269**
- P4 (`P4_FULL_POLYMER_597 (union of train PDBs in all 597 RR7 span pairs)`): removed **525** (12.30%), survivors **3744** (87.70%)
- Stage 1.5 reported-vs-recomputed count match: **True**
- Exact PDB-ID overlap of **3,744 P4 survivors** with pooled 5 eval cohorts (605 PDBs): **0**; per-cohort: CASF-85 0, PoseBusters-120 0, PB-Unseen-100 0, Sealed-R3-180 0, Sealed-R4-Drug-120 0

## 2. Dissection of the 15 Unknown-Chain-Role RR7 Pairs

- Unknown-chain-role span pairs: **15** (`{'LIGAND_BINDING_CHAIN__UNKNOWN_STRUCTURE_MISSING': 1, 'UNKNOWN_STRUCTURE_MISSING__LIGAND_BINDING_CHAIN': 14}`); distinct from mapped span train PDBs **525/525** and unmapped train sequence hashes **0**.
- Failed/unclassified RR7 structures: **17** (16 train, 1 eval); failure status counts `{'no_true_ligand_ccd_selected': 17}`; categories `{'missing_ligand_no_true_ligand_ccd_selected': 17}`; missing/failed mmCIF `0`, chain-resolution error `0`.
- Unknown-pair-involved train PDBs: **16** -> already P4-removed **16**, surviving P4 **0** (all_removed_by_p4=`True`, zero_surviving_p4=`True`).
- Rejected CCD reason counts across failed structures: `{'exclusion_set': 54, 'not_organic_or_heavy_lt_6': 1}`; present non-poly CCD occurrence counts: `{'1PE': 4, 'BTB': 1, 'COA': 1, 'DPO': 1, 'EDO': 3, 'HEM': 1, 'HOH': 17, 'MES': 1, 'MG': 2, 'PEG': 4, 'PG4': 4, 'PGE': 2, 'PLM': 2, 'PLP': 1, 'PO4': 2, 'SO4': 1, 'TAM': 1, 'TAR': 4, 'TLA': 2, 'TRS': 1}`.

| # | query_role -> target_role | fident | unknown-side PDB(s) / failure | train PDBs in pair (P4 removed / surviving) | eval PDBs in pair |
|---:|---|---:|---|---|---|
| 0 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.341 | 4aoh [no_true_ligand_ccd_selected] | 4aoh (1/0) | 1o0h (CASF-2016-285); 1u1b (CASF-2016-285); 1w4o (CASF-2016-285); 3d6q (CASF-2016-285); 3dxg (CASF-2016-285) |
| 1 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.891 | 4bx5 [no_true_ligand_ccd_selected] | 4bx5 (1/0) | 7nlv (PoseBusters-120) |
| 2 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.313 | 5z9j [no_true_ligand_ccd_selected] | 2zbz, 5z9j (2/0) | 9jkz (Sealed-R4-Drug-120) |
| 3 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.300 | 5z9j [no_true_ligand_ccd_selected] | 5z9j (1/0) | 7cl8 (PoseBusters-120) |
| 4 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.341 | 4ahk [no_true_ligand_ccd_selected] | 4ahk (1/0) | 1o0h (CASF-2016-285); 1u1b (CASF-2016-285); 1w4o (CASF-2016-285); 3d6q (CASF-2016-285); 3dxg (CASF-2016-285) |
| 5 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.952 | 3rds [no_true_ligand_ccd_selected] | 3rds (1/0) | 7nlv (PoseBusters-120) |
| 6 | `LIGAND_BINDING_CHAIN` -> `UNKNOWN_STRUCTURE_MISSING` | 0.319 | 1a30 [no_true_ligand_ccd_selected] | 1fmb (1/0) | 1a30 (CASF-2016-285); 1a30 (CASF-85) |
| 7 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.864 | 7caq [no_true_ligand_ccd_selected]; 7cas [no_true_ligand_ccd_selected] | 7caq, 7cas (2/0) | 7vq9 (PB-Unseen-100) |
| 8 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.341 | 5m9m [no_true_ligand_ccd_selected] | 5m9m (1/0) | 1o0h (CASF-2016-285); 1u1b (CASF-2016-285); 1w4o (CASF-2016-285); 3d6q (CASF-2016-285); 3dxg (CASF-2016-285) |
| 9 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.425 | 3lxm [no_true_ligand_ccd_selected] | 3lxm (1/0) | 6ysp (PoseBusters-120) |
| 10 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.341 | 5m9r [no_true_ligand_ccd_selected] | 5m9r (1/0) | 1o0h (CASF-2016-285); 1u1b (CASF-2016-285); 1w4o (CASF-2016-285); 3d6q (CASF-2016-285); 3dxg (CASF-2016-285) |
| 11 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 1.000 | 7ed1 [no_true_ligand_ccd_selected] | 7ed1 (1/0) | 7ed2 (PoseBusters-120) |
| 12 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.439 | 4p7y [no_true_ligand_ccd_selected] | 4p7y (1/0) | 7kb1 (PoseBusters-120) |
| 13 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.333 | 5m9c [no_true_ligand_ccd_selected] | 5m9c (1/0) | 1o0h (CASF-2016-285); 1u1b (CASF-2016-285); 1w4o (CASF-2016-285); 3d6q (CASF-2016-285); 3dxg (CASF-2016-285) |
| 14 | `UNKNOWN_STRUCTURE_MISSING` -> `LIGAND_BINDING_CHAIN` | 0.441 | 5k30 [no_true_ligand_ccd_selected] | 5k30 (1/0) | 7kb1 (PoseBusters-120) |

### Unknown-side failed-structure reasons (unique PDBs in the 15 pairs)

| PDB | train/eval | eval cohorts | failure status | present non-poly CCDs | rejected CCD reasons |
|---|---|---|---|---|---|
| 4aoh | train | — | `no_true_ligand_ccd_selected` | HOH, TAR, TLA | HOH:exclusion_set; TAR:exclusion_set; TLA:exclusion_set |
| 4bx5 | train | — | `no_true_ligand_ccd_selected` | EDO, HOH, PG4 | EDO:exclusion_set; HOH:exclusion_set; PG4:exclusion_set |
| 5z9j | train | — | `no_true_ligand_ccd_selected` | HEM, HOH, TAM | HEM:exclusion_set; HOH:exclusion_set; TAM:exclusion_set |
| 4ahk | train | — | `no_true_ligand_ccd_selected` | HOH, TAR | HOH:exclusion_set; TAR:exclusion_set |
| 3rds | train | — | `no_true_ligand_ccd_selected` | 1PE, HOH | 1PE:exclusion_set; HOH:exclusion_set |
| 1a30 | eval | CASF-2016-285, CASF-85 | `no_true_ligand_ccd_selected` | HOH | HOH:exclusion_set |
| 7caq | train | — | `no_true_ligand_ccd_selected` | HOH, PLM, PO4 | HOH:exclusion_set; PLM:exclusion_set; PO4:exclusion_set |
| 7cas | train | — | `no_true_ligand_ccd_selected` | DPO, HOH, MG, PLM, PO4 | DPO:not_organic_or_heavy_lt_6; HOH:exclusion_set; MG:exclusion_set; PLM:exclusion_set; PO4:exclusion_set |
| 5m9m | train | — | `no_true_ligand_ccd_selected` | BTB, EDO, HOH, PGE, SO4 | BTB:exclusion_set; EDO:exclusion_set; HOH:exclusion_set; PGE:exclusion_set; SO4:exclusion_set |
| 3lxm | train | — | `no_true_ligand_ccd_selected` | HOH, PG4 | HOH:exclusion_set; PG4:exclusion_set |
| 5m9r | train | — | `no_true_ligand_ccd_selected` | HOH, PEG, TAR, TLA | HOH:exclusion_set; PEG:exclusion_set; TAR:exclusion_set; TLA:exclusion_set |
| 7ed1 | train | — | `no_true_ligand_ccd_selected` | 1PE, COA, HOH, MG | 1PE:exclusion_set; COA:exclusion_set; HOH:exclusion_set; MG:exclusion_set |
| 4p7y | train | — | `no_true_ligand_ccd_selected` | 1PE, HOH, PEG | 1PE:exclusion_set; HOH:exclusion_set; PEG:exclusion_set |
| 5m9c | train | — | `no_true_ligand_ccd_selected` | HOH, PEG, TAR | HOH:exclusion_set; PEG:exclusion_set; TAR:exclusion_set |
| 5k30 | train | — | `no_true_ligand_ccd_selected` | 1PE, HOH, PEG, PGE, PLP, TRS | 1PE:exclusion_set; HOH:exclusion_set; PEG:exclusion_set; PGE:exclusion_set; PLP:exclusion_set; TRS:exclusion_set |

## 3. Residual Non-Span Local Sequence Similarity (P4 survivors vs 5 eval cohorts)

- MMseqs2 `15-6f452` easy-search (schema `v2_provenance_bound`): query 2615 unique sequences of 3,744 P4 survivors (sha256 `b24751ec48da48dd25d6ba03485f54f20e661251c3ca9a0abdcc37f6cb2407b4`), target 533 unique eval sequences across 5 cohorts (sha256 `c78395bb2205b9adb4eb318a20ce68f73e0dbeb7d7c81dc23a5525c7ca04b3e5`); parsed rows 53202, threads 2.

| Scope | any local fident>=0.30 (train PDBs) | domain fident>=0.30 & alnlen>=50 | high domain fident>=0.50 & alnlen>=50 | near-span fident>=0.30 & max(cov)>=0.50 |
|---|---:|---:|---:|---:|
| **Pooled 5 cohorts** | 3733 | 1551 | 87 | 222 |
| CASF-85 | 2420 | 221 | 31 | 50 |
| PoseBusters-120 | 3502 | 710 | 29 | 134 |
| PB-Unseen-100 | 3406 | 660 | 30 | 108 |
| Sealed-R3-180 | 3435 | 524 | 14 | 47 |
| Sealed-R4-Drug-120 | 3088 | 439 | 10 | 116 |

## 4. Residual Ligand & Scaffold Overlap (RDKit Morgan ECFP4 r=2, 2048-bit)

- P4 survivor ligand coverage: status OK **3744/3744**, UNKNOWN **0**, InChIKey available **3744**, non-empty Murcko scaffolds **2997** (empty acyclic 747).
- Eval ligand coverage (UNKNOWN counts by cohort): CASF-85 85/85 (UNKNOWN 0), PoseBusters-120 120/120 (UNKNOWN 0), PB-Unseen-100 100/100 (UNKNOWN 0), Sealed-R3-180 180/180 (UNKNOWN 0), Sealed-R4-Drug-120 120/120 (UNKNOWN 0)

| Scope | exact SMILES | exact InChIKey | ECFP4>=0.85 | ECFP4>=0.70 | exact non-empty Murcko scaffold | any audited ligand channel |
|---|---:|---:|---:|---:|---:|---:|
| **Pooled 5 cohorts** | 100 | 141 | 251 | 482 | 1136 | 1293 |
| CASF-85 | 0 | 0 | 0 | 0 | 503 | 503 |
| PoseBusters-120 | 22 | 34 | 50 | 187 | 723 | 761 |
| PB-Unseen-100 | 78 | 107 | 201 | 350 | 819 | 959 |
| Sealed-R3-180 | 0 | 0 | 0 | 108 | 770 | 791 |
| Sealed-R4-Drug-120 | 0 | 0 | 0 | 37 | 301 | 307 |

- Maximum ECFP4 Tanimoto pooled: **1.0**; CASF-85 0.6153846153846154, PoseBusters-120 1.0, PB-Unseen-100 1.0, Sealed-R3-180 0.84, Sealed-R4-Drug-120 0.8461538461538461

## 5. P4 vs P5 Candidate Purge Policy Comparison

| Policy | Removed from P4 | Survivors | Retention % | Unique seqs | MMseqs2 clusters | Unique ligands (canonical SMILES) | Unique InChIKeys | Unique Murcko scaffolds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `P4_FULL_POLYMER_597` | 0 | 3744 | 87.7020 | 2615 | 1509 | 2403 | 2356 | 1310 |
| `P5a_LIGAND_OVERLAP_VS_5_EVAL` | 251 | 3493 | 81.8224 | 2401 | 1396 | 2315 | 2292 | 1302 |
| `P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50` | 331 | 3413 | 79.9485 | 2350 | 1375 | 2266 | 2243 | 1270 |
| `P5c_LIGAND_OR_BROAD_DOMAIN_0_30_50` | 1682 | 2062 | 48.3017 | 1415 | 899 | 1433 | 1420 | 805 |

- Monotonicity: `P4 >= P5a >= P5b >= P5c` = **True** (`P4(3744) >= P5a(3493) >= P5b(3413) >= P5c(2062)`); nested removed/survivor sets: **True** / **True**.
- P4 reproduction vs Stage 1.5: `{'unique_sequences_matches_stage1_5': True, 'mmseqs_clusters_matches_stage1_5': True, 'unique_inchikey_matches_stage1_5': True, 'unique_murcko_scaffolds_matches_stage1_5': True}`.

## 6. P5b Residual-Leakage Deep Audit (3,413 Survivors)

- Policy: `P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50` — survivors **3413** (removed from P4 **331**; retention **79.9485%**); unique sequences **2350**, MMseqs2 clusters **1375**, unique canonical SMILES **2266**, unique InChIKeys **2243**, unique Murcko scaffolds **1270**; survivor PDB-ID sha256 `d09a93a10ac39877143b0bc4a7f055ae1e4185e68bd332d65262831531078617`.
- **P5B_ZERO_LEAKAGE_CERTIFIED = `False`** — zero channels are verified 0 on all 3,413 P5b survivors, but residual channels remain and the Sealed-R5 Lock-1 bidirectional cross-leakage audit is still pending.

### 6.1 Zero-Leakage Channel Verification (must all be 0)

| Scope | exact PDB overlap | exact SMILES | exact InChIKey | ECFP4>=0.85 | high domain fident>=0.50 & alnlen>=50 | unknown-role train PDBs | all zero verified |
|---|---:|---:|---:|---:|---:|---:|---|
| **Pooled 5 cohorts** | 0 | 0 | 0 | 0 | 0 | 0 | True |
| CASF-85 | 0 | 0 | 0 | 0 | 0 | 0 | True |
| PoseBusters-120 | 0 | 0 | 0 | 0 | 0 | 0 | True |
| PB-Unseen-100 | 0 | 0 | 0 | 0 | 0 | 0 | True |
| Sealed-R3-180 | 0 | 0 | 0 | 0 | 0 | 0 | True |
| Sealed-R4-Drug-120 | 0 | 0 | 0 | 0 | 0 | 0 | True |

### 6.2 Remaining Residual Leakage Channels on P5b Survivors

| Scope | moderate ligand ECFP4 [0.70, 0.85) | exact non-empty Murcko scaffold | broad local domain fident [0.30, 0.50) & alnlen>=50 | near-span fident>=0.30 & max(cov)>=0.50 | any local fident>=0.30 |
|---|---:|---:|---:|---:|---:|
| **Pooled 5 cohorts** | 229 | 942 | 1351 | 188 | 3405 |
| CASF-85 | 0 | 423 | 165 | 48 | 2171 |
| PoseBusters-120 | 86 | 589 | 597 | 122 | 3185 |
| PB-Unseen-100 | 131 | 650 | 566 | 91 | 3099 |
| Sealed-R3-180 | 65 | 675 | 445 | 39 | 3126 |
| Sealed-R4-Drug-120 | 17 | 246 | 379 | 107 | 2818 |

- Certification blockers: (1) Moderate ligand similarity (ECFP4 Tanimoto in [0.70, 0.85)) remains on P5b survivors. (2) Exact non-empty Bemis-Murcko scaffold matches remain on P5b survivors. (3) Broad local domain homology (fident in [0.30, 0.50) AND alnlen >= 50) remains on P5b survivors. (4) Near-span (fident >= 0.30 AND max(qcov, tcov) >= 0.50) and any-local (fident >= 0.30) sequence hits remain on P5b survivors. (5) Sealed-R5 Lock-1 has not been built/frozen and the bidirectional Lock-1 <-> training-corpus cross-leakage audit has not been run.
- Priority clean training candidate status: P5b is the priority clean training candidate ONLY after Sealed-R5 Lock-1 is built, frozen, and passes the bidirectional Lock-1 <-> training-corpus cross-leakage audit (Protocol v2 §8.1 step 3); STAGE2_TRAINING_AUTHORIZED remains False.

## 7. Verdict & Training Boundary

- **P4_ZERO_LEAKAGE_CERTIFIED = `False`** — False: P4 removes only the 525 train complexes participating in 597 RR7 span-overlap pairs; non-span residual ligand overlap and local protein homology remain on the 3,744 P4 survivors.
- **P5B_ZERO_LEAKAGE_CERTIFIED = `False`** — False: P5b removes ligand exact canonical SMILES/InChIKey/ECFP4>=0.85 and high-identity domain (fident>=0.50, alnlen>=50) overlap versus the 5 evaluation cohorts, leaving 3,413 survivors on which moderate ligand similarity ECFP4 [0.70, 0.85), exact non-empty Bemis-Murcko scaffold matches, broad local domain homology fident [0.30, 0.50) with alnlen>=50, near-span and any-local sequence hits remain; the future Sealed-R5 Lock-1 bidirectional cross-leakage audit also remains outstanding.
- Residual channel counts on P4 survivors: `{'ligand_exact_canonical_smiles_train_pdbs': 100, 'ligand_exact_inchikey_train_pdbs': 141, 'ligand_ecfp4_ge_0_85_train_pdbs': 251, 'ligand_ecfp4_ge_0_70_train_pdbs': 482, 'ligand_exact_murcko_scaffold_train_pdbs': 1136, 'ligand_any_audited_channel_union_train_pdbs': 1293, 'sequence_any_local_hit_ge_0_30_train_pdbs': 3733, 'sequence_domain_ge_0_30_aln_ge_50_train_pdbs': 1551, 'sequence_high_domain_ge_0_50_aln_ge_50_train_pdbs': 87, 'sequence_near_span_ge_0_30_max_cov_ge_0_50_train_pdbs': 222}`
- **STAGE2_TRAINING_AUTHORIZED = `False`**; `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`, `locked_v1_exists=False`, `vault_sealed=False`.
- **Training boundary:** R4.1 clean pose-ranker training STILL waits until Sealed-R5 Lock-1 is built, frozen, and cross-checked against the final training corpus (cross-leakage gate), followed by explicit owner authorization; STAGE2_TRAINING_AUTHORIZED is and remains False.
- Protocol v2 preregistration draft: `docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md`.

## 8. Limitations

- Audit is strictly read-only discovery/evidence work: no network, mmCIF downloads, docking/scoring, model training or inference, GPU, or Torch were used.
- P4 baseline removes only 597 span-pair train PDBs (525); non-span local homology, ligand/scaffold similarity, and the 15 unknown-chain-role RR7 pairs (all train PDBs involved are already in the 525 P4-removed set; 0 survive P4) are quantified here as residual leakage channels.
- Evaluation cohorts audited are the five cohorts with paired local raw predictions: CASF-85, PoseBusters-120, PB-Unseen-100, Sealed-R3-180, Sealed-R4-Drug-120 (605 unique PDBs). CASF-2016-285 and LIT-PCBA-10 are outside this five-cohort residual audit except where their RR7 span-pair target hashes clarify an unknown-role pair.
- Ligand ECFP4 is RDKit Morgan radius 2, 2048 bits; Murcko scaffold matching excludes empty acyclic scaffolds (reported separately). Missing/unparseable ligand SMILES are retained as UNKNOWN and excluded from positive match numerators.
- P5a/P5b/P5c are candidate stricter purge policies evaluated in silico only; selecting any policy requires owner approval, Sealed-R5 Lock-1 freeze, and the cross-leakage gate. STAGE2_TRAINING_AUTHORIZED remains False and locked_v1/ is absent.
- P5b deep audit verifies zero exact PDB/SMILES/InChIKey/ECFP4>=0.85/high-domain(0.50,50)/unknown-role overlap on the 3,413 P5b survivors, but moderate ligand similarity [0.70, 0.85), exact Murcko scaffold matches, broad local domain homology [0.30, 0.50), and near-span/any-local sequence hits remain; P5B_ZERO_LEAKAGE_CERTIFIED is False and P5b is the priority clean training candidate only after Lock-1 freeze and the bidirectional cross-leakage audit.
