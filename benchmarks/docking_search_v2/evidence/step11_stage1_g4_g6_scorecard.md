# Step 11 Stage 1 (G4/G6 Unblock Only) — Integrated Scorecard

- **Base:** `275e69427abb6fb401c1e25d3d39376db6dab5ec` (`origin/main`, v0.13.0-beta, PR #652)
- **Day-0 contract:** `93bece17f` (`step11_stage1_g4_g6_contract.{json,md}`)
- **Stage:** `STAGE_1_ONLY` — hard stop; **Stage 2 training NOT authorized** (`STAGE2_TRAINING_AUTHORIZED=false`)
- **Decision:** `HARD_STOP_STAGE_1_COMPLETE__G4_BLOCKED__G6_BLOCKED`
- **Claim flags:** all `False` (`claim_safe`, `calibrated`, `scientifically_validated`, `scientific_validity_green`, `product_qualified`)
- **Prohibitions verified:** 0 training/R4.1 runs, 0 weight/R4/Rust/native/frozen-physics/workflow/protected edits, 0 Sealed-R5 docking/rescoring/inference/RMSD runs, no surrogate `-e_v040` fallback, no version bump (v0.13.0-beta), no push/PR/tag, no Stage 2, GPU jobs 0, no raw data/binaries in git.

## Worker Provenance

| Worker | Branch | Code commit | Evidence commit | Merge | Result |
|---|---|---|---|---|---|
| w1-io-physics | `w1/step11-stage1-g4` | `1493f4b3814cded33366a5d9590f5af2dc5586d9` | `1376458b9809a7d57b315b7187c6136f0288b067` | `cdeb23e3b` | G4 BLOCKED, 10 tests pass |
| w3-viewer-native | `w3/step11-stage1-g6` | `cde39579bb93e22ac2f6a8d663d58045c74a75e7` | `5d8582280` | `fac68c21e` | G6 BLOCKED, 3 pass/1 skip |
| w2-api-ops | `w2/step11-stage1-governance` | `2e654057991abeb7ec1d02a0cb7ae71eca4603e5` | `2f656f5b381ec750a70324ea1a0d886e30b31891` | `7df60602d` | governance 60 tests pass |

## Gate Scorecard (strict statuses)

| Item | Status | Evidence |
|---|---|---|
| **MMSEQS2_PROVISIONED** | **PASS** | MMseqs2 `15-6f452` AVX2 static, version output `6f45232…`, binary sha `190a6f34…7ff7`, tarball sha `8dc61321…0a6d`; real `easy-search` executed; governance `verify_mmseqs2_attestation` real receipt PASS |
| **G4_LICENSE_AND_PROVENANCE** | **PASS** | BindingDB_Articles_202612_tsv.zip 18,273,207 B sha `46d8c7b8…669`; 93,709 rows: direct BindingDB raw `"Curated from the literature by BindingDB"` 93,023 accepted/mapped to canonical BindingDB CC BY 4.0; ChEMBL 426 + Taylor Research Group UCSD 260 rejected; RCSB PDB CC0 1.0 verified; governance whitelist tests pass. Caveat: raw label differs from literal whitelist token; documented fail-closed mapping. |
| **G4_LEAKAGE_AUDIT** | **FAIL** | Real MMseqs2/RDKit/PDB audit executed; retained new G4 splits 0 leakage (71 clean groups / 257 flagged of 328 merged; LIT-PCBA 1,565,523 ligands scanned). **RR7 re-audit found full-chain threshold violation in existing R3.5 train-vs-eval**: 2,853 train vs 632 eval sequences, 54,559 local fident≥0.30, **611 full-chain pairs ≥0.30, max fident 1.0**, contradicting prior locked max 0.299401; prior-side binding-site 3D refs incomplete (conservative sequence-position screen 116/123 targets, 7 missing fail-closed). Not certifiable as overall clean. |
| **G4_TIER_A_STRICT** | **BLOCKED** | License cleared + retained leakage zero + real MMseqs2, but independent_eval N<200 for both: **Kd 2, Ki 14** (raw Tier-A groups Kd 47 / Ki 121). Never used surrogate fallback. |
| **G4_TIER_B_RELAXED** | **DIAGNOSTIC_ONLY** | Tier-B Relaxed-Conditions diagnostic only, NOT promoted: Kd 10 (eval 2), Ki 23 (eval 4); Tier-A+B inclusive Kd 15, Ki 56. |
| **G6_SEALED_R5_LOCK1** | **BLOCKED** | RCSB Search v2 14,146 entries → R_free≤0.28 13,326 → drug-like/stereo RDKit 3,166 entries/3,333 ligands → downloaded/audited 2,800 mmCIF (366 prefilter entries not downloaded) → strict crystal checks 837 → **PoseBusters 0.3.1 dock+redock crystal self-check 772 pass**. After leakage filter vs all prior cohorts + W1 G4 pool: **47 default / 89 seq-id-mode / 82 global-pairwise clean**, all **< hard min 100** (target 150–180; 58 self clusters largest 603, <150 clusters). **Lock-1 NOT sealed**: `locked_v1/` absent, `lock_state=LOCK1_NOT_SEALED_BLOCKED`, `sealed_r5_manifest_sha256=null`; 0 docking/inference/RMSD runs; filters NOT weakened. |
| **STAGE2_TRAINING_AUTHORIZED** | **false** | Explicit owner approval required; Stage 1 hard stop; G4/G6 blocked. |

## Coordinator Cross-Verification (merged main)

- Stage 1 tests: **73 passed, 1 skipped** (w1 10, w2 60, w3 3+1 vault-absent skip); ruff new Python **0 errors**.
- Governance against real artifacts:
  - `verify_mmseqs2_attestation(/tmp/step11_stage1/mmseqs_ready.json)` → **PASS**.
  - `validate_source_license` → BindingDB_direct/RCSB_PDB PASS; ChEMBL/PDBbind/unknown/blank REJECT fail-closed.
  - `validate_no_surrogate_affinity(real W1 manifest)` → **PASS**.
  - `validate_kd_ki_separation`: separate Kd (15 records) PASS and separate Ki (56 records) PASS; mixed Kd+Ki list fails closed `kd_ki_pooled` by design.
  - `verify_sealed_r5_vault_lock1(real W3 evidence, locked_v1)` → fail-closed as expected (`LOCK1_NOT_SEALED_BLOCKED`, vault dir missing).
  - `detect_vault_tampering` → `fail_closed=true` with `vault_dir_missing`/`vault_manifest_invalid`/`vault_lock_state_invalid`.
- Overlap W1 G4 splits vs W3 clean candidates: **PDB ID 0, InChIKey 0, full-chain sequence hash 0, binding-site sequence hash 0** (W3 reported clean overlap by cohort 0). **No Sealed-R5 Lock-1 exists**, so Lock-1 overlap verification is N/A; only clean candidate pool checked.

## Persistent Data (not in git)

- W1 G4: `/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/` **0.432 GiB** (archive, 458 mmCIFs 324 MB, caches/mmseqs/FASTA); handoff `/tmp/step11_stage1/g4_exclusion_pool.json` 716,787 B sha `292f6873…60604` (17,075 PDB IDs, 1,810 ligand InChIKeys/SMILES, 1,263 target sequences).
- W3 vault: `/home/betelgeuze/.betelgeuze/sealed_r5_vault/candidates` (2,800 `.cif.gz`) + `work/`; **no `locked_v1/`**; compact candidate inventory sha `b6d35a19…6e85`.
- MMseqs2: `/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/`.
- Disk free 120→121 GiB (≥25 GiB); GPU jobs **0**.

## Residual Risks / Why Blocked

1. **G4 Tier-A Strict BLOCKED** — independent_eval N Kd 2 / Ki 14 < 200; no R4.1/affinity training allowed.
2. **G4 leakage audit FAIL** — RR7 real MMseqs2 exposes 611 full-chain overlap pairs (max 1.0) in existing R3.5 lineage contradicting prior locked reference; prior-side 3D binding-site contact refs incomplete; owner review required.
3. **G6 Sealed-R5 Lock-1 BLOCKED** — clean candidates 47/89/82 after strict frozen filters < hard min 100; didn't weaken filters/seal partial vault; 366 prefilter entries not downloaded.
4. BindingDB raw direct curation label mapping caveat (`Curated from the literature by BindingDB`); no independent legal review.
5. Tier-B diagnostic counts small; never promoted; no Stage 2/training/sealed evaluation; all claim flags False.

**Hard stop maintained.** Do not enter Stage 2 without explicit owner approval.
