# Step 11 Stage 1.3 — 3-Worker Research Discovery Summary (Diagnostic Only, Zero Promotion)

- **Schema:** `betelgeuze.step11_stage1_3_discovery_summary/1.0.0`
- **Stage:** `STEP11_STAGE1_3_RESEARCH_DISCOVERY` (integration branch `research/step11-stage1-3-discovery`, local-only)
- **Base commit:** `f4b84b921b06f3055a52f00f2e69fcf03e220ed2` (`main` remains untouched at this commit; not pushed, no PR, no tag, Stage 2 not entered)
- **Decision:** `STAGE_1_3_DISCOVERY_COMPLETE__NO_GO_STAGE2__NO_GO_PROTOCOL_V2_313_TARGET__KEEP_TRAINING_BLOCKED`
- **Claim flags:** all five strictly `False`
- **Hard boundaries verified:** 0 GPU jobs; 0 Torch imports; 0 R4.1 training/inference; 0 Sealed-R5 docking/scoring/RMSD; `locked_v1/` absent; 0 network downloads; 0 license-restricted ingestion; 0 protected/frozen edits; 0 existing Stage 1 evidence edits; version remains `v0.13.0-beta`; all 3 resident workers alive.

## Worker Provenance (merged onto local `research/step11-stage1-3-discovery`, 0 conflicts)

| Worker | Branch | Code commit | Evidence commit | Merge commit | Tests |
|---|---|---|---|---|---|
| w1-io-physics | `w1/step11-stage1-3-g4-drop` | `48a1c75ee488375bf6299c16f374784526bf8352` | `c40fcb80bdb0809f28fb75db52d81fce329aabe1` | `ac8eb46ca0cbd7a96d6a23e4d511258fafadc9d3` | 4 passed |
| w2-api-ops | `w2/step11-stage1-3-rr7-chains` | `4f6ee6959b1ac7f531cf65376f6dce22a531d23e` | `8ab3548cf0de79ad1c4974126797144046e4277e` | `495edd0c88cd86b6db3e7a1d84a87b185d977672` | 7 passed |
| w3-viewer-native | `w3/step11-stage1-3-g6-313` | `d225591e83e5b3228efede6e699509161648dd2f` | `0fcef125e3629441f487371402cc30bb29b20911` | `cb3e75f6715730e532c2344f40449384e905471d` | 7 passed |

## 1. W1 — G4 `2,616 → 577` Drop Dissection & Commercial Source Audit

**Exact accounting (asserted):** 2,627 candidate endpoint records = 11 no ligand match + 2,616 ligand-matched = 577 verified sequence-retained + **2,039 dropped**. Mutually exclusive primary reasons sum to **2,039**:

| Primary drop reason | Rows | % of 2,039 |
|---|---:|---:|
| `sequence_identity_or_coverage_threshold_rejection` | 877 | 43.01% |
| `unrelated_or_no_homology_sequence` | 752 | 36.88% |
| `construct_mutation_chimera_sequence_mismatch` | 392 | 19.23% |
| `multi_chain_heteromer_or_multi_target_mapping_ambiguity` | 18 | 0.88% |
| `missing_uniprot_or_pdb_chain_mapping_or_missing_pdb_metadata` | 0 | 0% |
| `obsolete_superseded_or_unreleased_pdb_id` | 0 | 0% |
| `isoform_or_accession_parsing_failure` | 0 (not locally observable; no accession fields) | 0% |
| `other_or_unclassified` | 0 | 0% |
| **Total** | **2,039** | **100%** |

- **False-rejection audit (exact relative to declared MMseqs2 15-6f452 alignment search, 483 unique dropped target sequences vs 9,545 unique PDB polymer sequences, min-seq-id 0.25/s=7.5, 235,981 raw rows → 3,188 relevant → 2,891 valid alignments with both spans ≥20 aa):**
  - Retained 577 = 205 exact-any + 372 containment-only; dropped records with exact/containment match = **0**.
  - Plausible false-rejection candidates: identity ≥0.90 **406/2,039 = 19.91%**, ≥0.95 **370**, ≥0.99 **329**; any full-chain span hit ≥0.30/cov≥0.80 **830 (40.7%)**; ≥0.90 with full-chain span **293**, ≥0.90 partial/construct **113**; no valid hit at floor 641; 81 dropped records have short-chain-only PDB occurrences.
- **Recovery dry-run under Stage 1.2.2 governance (no rule weakening):**
  - Current exact/containment rule recovers **0** records; projected clean groups remain **71** (Tier-A unique Kd 5 / Ki 33; eval Kd 1 / Ki 4).
  - Hypothetical simulated construct/isoform recovery (fident ≥0.90 + span coverage ≥0.80 + strict local CIF 3D confirmation, **not current rule**): 286 sequence-eligible (112 Tier-A) → 68 CIF-confirmed → **25 new Tier-A dedup groups, ALL 25 flagged/removed by existing leakage filters** (full-chain 22, missing contact set 19, LIT 18, ligand Tanimoto 3, binding site 2, raw PDB overlap 1) → **0 clean new Tier-A groups**.
  - Metadata-only upper-bound sensitivity (not allowed): 286 recovered / 112 Tier-A → 98 new Tier-A groups (27 Kd/71 Ki), but strict leakage-clean **0**; ignoring disallowed flags gives at most Ki 37 new clean → total Kd 5 / Ki 70, still <200/assay. Absolute theoretical all-2,616 upper bound = 1,973 kept groups / 727 Tier-A (126 Kd/601 Ki), unverified/unattainable under current rules.
  - Unified split projection over 71 existing clean groups via shared core: 19 components, assignment matches Stage 1.1 v2 (train 42/dev 12/cal 5/eval 12); `verify_unified_split_independence` **pass=True, 0 violations**, 71 unique groups, digests emitted; `evaluate_g4_promotion_gate` remains **BLOCKED** with failed checks `binding_site_coverage_not_verified_3d_complete`, `tier_a_eval_min_n_not_met`. (`/tmp/step11_stage1/mmseqs_ready.json` absent after tmp cleanup; attestation revalidated from frozen evidence + actual binary/stage SHAs.)
  - **Conclusion: N≥200 Tier-A independent_eval from current BindingDB Articles cache alone under Stage 1.2.2 rules is NOT realistically reachable.**
- **Commercial-permissive source matrix (metadata/license/feasibility only; NO restricted ingestion/download):**
  - **BindingDB full CC BY 4.0 direct-curated catalog beyond local Articles snapshot** — commercial-clean direct source (exclude ChEMBL/Taylor raw rows fail-closed), 3D via RCSB CC0; **NOT INGESTED**, yield **UNKNOWN** not locally measurable; highest-priority owner-authorized acquisition + same funnel/recovery/3D/leakage/gate audit.
  - Local BindingDB Articles baseline — measured Tier-A Kd 5 / Ki 33, eval Kd 1 / Ki 4; insufficient.
  - ChEMBL CC BY-SA 3.0 — share-alike/derivative obligations; not commercial-clean under current whitelist; rejected/legal review required; not ingested.
  - BioLiP2/BioLiP/HiQBind/PDBbind — NC; excluded. BindingMOAD/PLINDER — license/provenance UNKNOWN locally, fail-closed not whitelisted; owner/legal review required. RCSB PDB CC0 — structure source only; PubChem/PDSP rejected.
  - **Recommendations:** (1) owner-authorized full BindingDB CC BY 4.0 direct-curated acquisition; (2) do not weaken rules; (3) extract prior-side 3D contact refs (0/5,084) and missing candidate contact sets (116/123) to move off `PARTIAL_3D_SITE_UNVERIFIED`; (4) legal-cleared commercial source/license strategy; (5) N≥200 requires new authorized commercial-clean data acquisition + closed 3D/leakage gaps.

## 2. W2 — RR7 597 Span Pairs Root-Cause Dissection

- **Exact counts:** 73,041 hits; local fident≥0.30 54,559; **span full-chain 597**; legacy alnlen **611** (legacy-only-not-span 14); identical sequence-hash 31; gap-inflated total 274 (fident≥0.30 70, legacy-full 63, span-full 63); max fident 1.0; train 2,853 sequences vs eval union 632.
- **Exact 3×3 span matrix (rows=train/query, cols=eval/target; order BINDING / AUXILIARY / UNKNOWN; sum = 597 asserted):**

| train \ eval | BINDING | AUXILIARY | UNKNOWN | total |
|---|---:|---:|---:|---:|
| **BINDING** | 16 | 0 | 3 | 19 |
| **AUXILIARY** | 0 | 0 | 0 | 0 |
| **UNKNOWN** | 188 | 0 | 390 | 578 |
| **total** | 204 | 0 | 393 | **597** |

- Legacy 611 matrix: B `[16, 0, 3]`, A `[0, 0, 0]`, U `[190, 0, 402]`. All AUXILIARY/BA/AA cells are 0 in both.
- Local 3D: 758 local structures (757 with mapped chains: 458 candidate CIFs + 180 Sealed-R3 + 120 Sealed-R4; 5UPJ unclassified, 8AAU chain A unmatched), 1,431 chain observations (1,106 contacting / 325 non-contact), 755 unique local PDBs; prior sequence roles B 252 / A 14 / U 3,188, 69 mixed-role sequences. Span unique query B 8/U 301; target B 57/U 128 (12 mixed target seqs; 42 pairs involve a mixed-role seq).
- **Expansion per cell (span pairs | metadata occurrence pairs | unique metadata train/eval PDBs | expanded local 3D obs pairs):** BB 16 | 36 | 11/16 | 32; B-U 3 | 7 | 4/3 | 0; U-B 188 | 609 | 145/63 | 0; U-U 390 | 4,152 | 418/141 | 0. Overall span expansion 4,804 occurrence pairs, unique train 525 / eval 206 PDBs. Top PDBs/sequence clusters per cell in evidence (sequence clusters are synthetic `seqcluster:<comp_id>` labels; no family names fabricated).
- **Day-0 multi-modal audit (both-side local 3D only, no extrapolation):** 16/597 sequence pairs both-side local binding-chain 3D auditable; 581 missing/UNKNOWN (390 both unknown, 191 one side unknown). 30 expanded local binding-chain structure pairs audited: binding-site contact identity ≥0.40 **14/16** sequence pairs (30/30 expanded); exact InChIKey **7**, exact canonical SMILES **7**, ECFP4≥0.85 **7** (12/30 expanded); max contact identity 1.0, max Tanimoto 1.0; 0 missing ligand descriptors. Exact-IK examples include RAL (raloxifene), TOP (trimethoprim), WYU, SIM (simvastatin acid), XM9, UEP.
- **Legacy `0.299401` reconciliation (exact):** reconstructed 304 legacy ref sequences = 184 unique CASF-2016-285 + 120 additional Sealed-R3 metadata sequences; PB-120/PB-Unseen were skipped because legacy `posebusters308_sequences` keys are `<PDB>_<LIG>` (308/308 contain `_`, 0 match bare PDB IDs); Sealed-R4 and LIT-PCBA absent from legacy audit. Legacy eval PDB union 685 vs RR7 eval union 815 (seqs 304 vs 632). Top manifest cases 5I5P/5IGA/5IZZ/6S00 vs ref_index 262 reproduce identity 0.299401; `3akm vs 1tow` global identity 0.328244 but 0 shared exact 4-mers so legacy 4-mer prefilter skipped it (manifest 0.267176). Of 597 span pairs, 115 targets are in legacy 304 (CASF 72, SealedR3 47), 482 are not (PB120 176, PB-Unseen 151, SealedR4 146, LIT 9). **No claim legacy arithmetic was wrong; no claim R3.5 invalidated.**
- **`RR7_ROOT_CAUSE_STATUS = UNRESOLVED_MISSING_3D`:** 581/597 (97.32%) span pairs have an unknown 3D side; 16/597 (2.68%) locally confirmed B-B; 0 auxiliary cells; missing local 3D is the dominant limitation, with no extrapolation to 581 unknown pairs.

## 3. W3 — G6 Priority 313 Protocol v2 Feasibility

- **Scope verified:** 1,012 lini entries → 529 symmetric-with-other-nonpoly (matches Stage 1.2.1) → **229** no_other_nonpoly_within_5A + **84** only_solvent_or_buffer_within_5A = **313**, zero overlap; excluded 68 solvent+other / 148 only non-solvent other; missing CIFs 0. Artifact label: `PROPOSED_V2_FEASIBILITY_ONLY`, `applied_to_stage1=false`, `locked_v1_exists=false`, zero runs.
- **Per-pocket ≤5.0 Å audit (all 313, 761 chosen-copy pockets, 0 parse errors):** pooled 229 no-contact → 229 per-pocket no-contact; pooled 84 solvent-only → **32 become clean-copy no-contact** + 52 remain solvent-only; canonical copy buckets **261 no-other / 52 solvent-only**. Deterministic canonical rule selects cleanest copy.
- **PoseBusters 0.3.1 crystal self-check (dock+redock; crystal only; no docking/inference):** **232 pass / 81 reject** (229 stratum 169 pass/60 reject; 84 stratum 63 pass/21 reject); reject reasons `template_atom_mismatch` 47, `pb_failed` 32, `rdkit_sanitize_failed` 2; per-check failures: minimum_distance_to_protein 62, volume_overlap_with_protein 4, double_bond_flatness 4, internal_energy 2 (combined configs).
- **MMseqs2 15-6f452 span + LIT leakage (232 PB-pass, 169/63):** PDB overlap 15; exact ligand 49; ECFP4≥0.85 49; site default 44 / short 51; full-chain local 192 / short 163 / span 148 / global pairwise 95; LIT full 1,565,523 rows scanned (invalid 0): 22 exact, 32 Tanimoto≥0.85. Binding-site status `PARTIAL_3D_SITE_UNVERIFIED` (308 true crystal 3D refs vs 4,775 fallback UNKNOWN). G4 exclusion `/tmp` pool absent at audit time; cached `prior_cohorts` G4-BindingDB-pool (17,075 PDB IDs, 1,810 ligands) + ref maps verified; G4 vs non-G4 PDB overlap new PB passes 9 vs 6 (0 both).
- **Post-LIT rescued clean counts (229/84 strata):** Default 22 (14/8), Seq-id 37 (24/13), Global 36 (24/12), Span-A 43 (29/14), Span-B 44 (29/15). Existing-772 cluster regression reproduced exactly: unified span 225/68, local 58/603, legacy alnlen diagnostic 223/68.
- **Net independent-cluster increment vs every baseline (canonical unified span clustering via shared core):**

| Baseline | Base clusters | Rescued clean (total/229/84) | New independent clusters (229-only/84-only/mixed) | Total clusters after union | Clean delivered total | Deficit to 150 | Verdict |
|---|---:|---|---:|---:|---:|---:|---|
| Default 47 | 15 | 22 (14/8) | 1 (0/0/1) | 16 | 69 | 134 | DOES_NOT_REACH |
| Seq-id-mode 89 | 35 | 37 (24/13) | 10 (6/3/1) | 45 | 126 | 105 | DOES_NOT_REACH |
| Global-pairwise 82 | 33 | 36 (24/12) | 9 (6/2/1) | 42 | 118 | 108 | DOES_NOT_REACH |
| Span-sensitivity-A 120 | 46 | 43 (29/14) | 14 (9/4/1) | 60 | 163 | 90 | DOES_NOT_REACH |
| Span-sensitivity-B 118 | 47 | 44 (29/15) | 15 (9/5/1) | 62 | 162 | 88 | DOES_NOT_REACH |

- **Honest verdict:** `DOES_NOT_CLOSE_150_INDEPENDENT_CLUSTER_GAP_UNDER_ANY_BASELINE`; best total independent clusters 62 (Span-B), deficit **88**; default total 16, deficit **134**. Not applied to Stage 1; no vault sealing.

## 4. Coordinator Go / No-Go Options (Zero Spin)

| Decision | Recommendation | Basis |
|---|---|---|
| **Stage 2 training / R4.1 / Sealed-R5 evaluation** | **NO-GO** | G4 Tier-A Strict BLOCKED; G6 Lock-1 BLOCKED; all claim flags False; Stage 2 not authorized. |
| **G4 Tier-A official promotion** | **NO-GO / BLOCKED** | Current Articles cache: exact recovery 0; simulated recovery 0 clean new Tier-A groups; eval Kd 1/Ki 4 < 200; binding-site 3D `PARTIAL_3D_SITE_UNVERIFIED`. |
| **G6 Sealed-R5 Lock-1 sealing** | **NO-GO / BLOCKED** | Frozen clean 47/89/82 < 100; priority-313 Protocol v2 gives at most 60 total clusters (deficit 90) or 16 default (deficit 134) vs 150; `locked_v1/` absent, 0 runs. |
| **Protocol v2 priority-313** | **NO-GO for closing ≥150 cluster gap** | 313 = 229+84; PB 232 pass; new clean 22–44; new independent clusters 1–15; total clusters 16–62; deficits 134/105/108/90/88. |
| **Next research (owner-authorized only)** | **CONDITIONAL GO** | (1) acquire full BindingDB CC BY 4.0 direct-curated catalog beyond local Articles snapshot; (2) extract prior-side 3D contact refs (0/5,084) and missing candidate contact sets to resolve `PARTIAL_3D_SITE_UNVERIFIED` and RR7 `UNRESOLVED_MISSING_3D`; (3) legal/licensing review for ChEMBL share-alike / BindingMOAD / PLINDER; (4) no rule weakening, no restricted ingestion, no Stage 2, no sealing; (5) priority-313 alone insufficient for 150 independent clusters. |

## 5. Integrated Verification (research/step11-stage1-3-discovery)

- **Tests:** `python3 -m pytest -q tests/unit/test_step11_stage1_*.py` → **231 passed, 0 failed, 1 skipped** (pre-existing conditional old `locked_v1` absence).
- **Lint:** `python3 -m ruff check benchmarks/docking_search_v2/step11_*.py tests/unit/test_step11_stage1_*.py` → **All checks passed**.
- **Diff/hygiene:** `git diff --check` clean on base and origin/main ranges; `tools/check_repository_hygiene.py --base origin/main --head HEAD` → **pass** (53 changed files).
- **Zero-Torch probe:** all 3 new Stage 1.3 scripts import with `sys.modules["torch"]=None` and no `import torch`.
- **Boundaries:** protected/frozen/existing Stage 1 evidence diff **0**; version `v0.13.0-beta`; `locked_v1/` absent; `main` still `f4b84b921b06f3055a52f00f2e69fcf03e220ed2`; workers alive; no push/PR/tag.
- **Evidence sizes:** w1 JSON 100,537 B / MD 25,701 B; w2 JSON 1,025,039 B / MD 16,093 B; w3 JSON 204,772 B / MD 36,831 B (all <2 MiB; all claim flags false).

## 6. Residual Risks / Unknowns

1. **Stage 2 / Sealed-R5** remain NO-GO; zero runs; all claim flags false.
2. **G4**: exact-rule recovery 0; simulated construct/isoform recovery 0 clean new Tier-A groups; full BindingDB CC BY 4.0 direct-catalog yield UNKNOWN until owner-authorized acquisition; binding-site 3D verification incomplete (prior 3D refs 0/5,084; candidate contact sets 116/123).
3. **RR7**: `UNRESOLVED_MISSING_3D` — 581/597 span pairs lack local 3D on ≥1 side; 16 local B-B, 0 auxiliary; legacy 0.299401 tied to restricted 304-sequence population (PB-120/PB-Unseen skipped by key mismatch; Sealed-R4/LIT absent); not claimed arithmetic error or R3.5 invalidation.
4. **W1 false-rejection rates** are exact relative to declared MMseqs2 sensitivity and dropped records' own ligand-matched PDB polymer sequences; 81 short-chain-only PDB records excluded from alignment; plausible rejections are not proven recoverable under governance.
5. **G6 priority-313** is `PROPOSED_V2_FEASIBILITY_ONLY` (not applied): 32 pooled-solvent-only cases become clean per-pocket; PB 232 pass/81 reject; rescued clean 22–44; best total clusters 62 vs 150 (deficit 88); binding-site status `PARTIAL_3D_SITE_UNVERIFIED`.
6. **Temporary handoff artifacts** `/tmp/step11_stage1/mmseqs_ready.json` and `/tmp/step11_stage1/g4_exclusion_pool.json` were absent at audit time after `/tmp` cleanup; workers verified frozen attestation evidence and cached `prior_cohorts` G4 pool hashes; persist durable copies if future stages need them.
7. **Git topology**: `research/step11-stage1-3-discovery` is local-only and not merged into `main`; no push/PR/tag; three resident workers remain alive for future turns.
