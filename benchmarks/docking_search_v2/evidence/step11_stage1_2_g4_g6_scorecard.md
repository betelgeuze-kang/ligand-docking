# Step 11 Stage 1.2 Adversarial Remediation Scorecard & Contract Addendum

- **Schema**: `betelgeuze.step11_stage1_2_g4_g6_scorecard/1.0.0`
- **Base commit**: `253719836` (`origin/main`: `275e69427`, `v0.13.0-beta` unchanged)
- **Scope**: Stage 1.2 remediation of all 4 P0 and 4 P1 findings from the external adversarial re-review of Stage 1.1. Zero GPU runs, zero `R4.1` training, zero `Sealed-R5` docking/inference/RMSD, `locked_v1/` remains absent, all 5 `claim_flags = False`.

---

## 1. Contract Superseding Addendum (Resolves Stage 1 vs Stage 1.1 Contradiction)

Historical frozen files `step11_stage1_1_contract.{json,md}` remain byte-identical for provenance; this Stage 1.2 addendum supersedes their loose `min_eval_n >= 0` / generic assay key / non-`BLOCKED` G6 clauses:

1. **`P0-01` — G4 Official Promotion Gate (`evaluate_g4_promotion_gate`)**:
   - Allowed assay keys restricted strictly to `{"Kd", "Ki"}` (`IC50`, `EC50`, and arbitrary keys always fail closed with `tier_a_eval_assays_invalid`).
   - Official promotion floor hard-fixed at `min_eval_n >= 200` (`min_eval_n < 200` fails closed with `min_eval_n_below_official_floor`).
   - Non-official threshold experiments separated into `diagnose_g4_gate_sensitivity(...)` (`official_promotion_authorized = False` always).
   - **Mandatory unique-group & full content-identity binding (fail-closed)**: missing unique-group evidence (`records_split_digest_sha256`, `records_content_digest_sha256`, `audit_inputs_digest_sha256`, `audit_protocol_digest_sha256`, `unique_group_count`, `records_match_unique_groups`, `unique_tier_a_eval_counts`) ALWAYS fails closed (`BLOCKED`). When `records` are supplied alongside `unified_split_audit`, BOTH `records_split_digest_sha256` AND full molecular/sequence/PDB/site `records_content_digest_sha256` MUST match identically between both (prevents both mixed-dataset combinations AND same-`group_id` InChIKey/SMILES/sequence mutations).
2. **`P0-02` — G6 Evidence Integrity (`evaluate_g6_evidence_integrity`)**:
   - Allowed statuses explicitly enumerated as `{"SEALED", "BLOCKED"}`; `UNKNOWN`, `FAIL`, `""`, or any unregistered value forces `BLOCKED`.
   - Top-level vs `vault.locked_v1_exists` conflicts, top-level vs `vault.sealed_r5_manifest_sha256` conflicts (`sealed_manifest_sha256_conflict`), and `status` vs `lock_state` conflicts fail closed (`BLOCKED`).
   - Standalone boolean `vault_verified=True` and bare `{"ok": True}` shortcuts are **prohibited**.
   - `"SEALED"` is permitted **only** when `status == "SEALED"`, `lock_state == "LOCK1_UNTOUCHED"`, consistent `locked_v1_exists is True`, valid matching 64-hex `sealed_r5_manifest_sha256` across all declared locations, structured `verify_sealed_r5_vault_lock1` output (`ok`, `lock_state == "LOCK1_UNTOUCHED"`, `all_files_exist`, `all_files_read_only`, `all_sha256_match`, `files_checked >= 1`, mandatory non-empty `vault_dir` & `manifest_path`, `runs == 0`, `claim_flags == False`), exact `vault_verification.manifest_sha256 == sealed_r5_manifest_sha256`, matching declared `vault_dir` / `manifest_path`, all 3 `runs == 0`, and all 5 `claim_flags == False`.
3. **`P0-03` — Unified Split Validator (`verify_unified_split_independence`)**:
   - Rejects empty `records` (`empty_records_prohibited`).
   - Rejects duplicate `group_id` rows even within the same split (`duplicate_group_id`, enforcing `len(records) == unique_group_count`).
   - Supports optional `expected_group_ids` completeness verification (`expected_group_id_mismatch`) and emits recomputed `unique_counts_by_split` & `unique_tier_a_eval_counts`.
4. **`P0-04` — Single Canonical Wiring**:
   - `step11_g4_bindingdb_pipeline.evaluate_g4_gate` and `audit_unified_splits_v2` delegate directly to `step11_data_governance.{evaluate_g4_promotion_gate, verify_unified_split_independence}`.
   - `build_unified_split_governance_inputs_v2(manifest)` emits the exact 5 kwargs accepted by `verify_unified_split_independence(**inputs)` (zero `TypeError`).
   - `step11_g6_sealed_r5_builder.summarize_blocked_status` delegates directly to `step11_data_governance.evaluate_g6_evidence_integrity`.

---

## 2. Live Empirical Re-Audits (`P1-01` & `P1-02`)

### `P1-01` — G4 Candidate vs Prior Cohort Unified Span Coverage Re-Audit
- Replaced legacy `alnlen / len` at `step11_g4_bindingdb_pipeline.py` with canonical `aligned_span / len` (`is_full_chain_hit`).
- Evidence: [step11_stage1_2_g4_prior_span_reaudit.json](file:///home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step11_stage1_2_g4_prior_span_reaudit.json) (`search.m8` SHA-256 `cf87c9d5...508a`, 3,369 hits):
  - Legacy `alnlen` full-chain hits: **`531`** → Unified `span` full-chain hits: **`517`** (`Δ = -14`, exact match to adversarial audit).
  - Flagged query sequences: **`70` → `70`** (`0` dropped); flagged groups: **`218` → `218`** across all `328` deduplicated groups; clean denominator under legacy `qseq,tseq` binding-site cache: **`71` → `71`** (`clean_denominator_invariant_71 = true`).
  - **Critical PR #653 `qaln,taln` gapped-alignment & complex-attribution recheck**: Running MMseqs2 `15-6f452` with corrected gapped `qaln,taln` (`3,369` hits, 100% `len(qaln) == len(taln) == alnlen`) and separating **own verified complex `(pdb_id, comp_id)` contact attribution** from **other-complex same-sequence preventive attribution** revealed that across all `328` groups, `293` are flagged by their own complex (`+3` other-complex-only = `296`), and among the historical `71` clean groups, **`51 / 53` (`96.2%`) are flagged by their own verified complex** while **`2`** (`G4GROUP:6e92b20ee9bb750e03ad`, `G4GROUP:995e97aafbef25ba16b7`) are flagged solely via another complex on the same sequence — leaving **`20` clean groups** under strict own-complex attribution (Tier-A `Kd 0 / Ki 5`) or **`18` clean groups** under own-complex + sequence-level preventive (Tier-A `Kd 0 / Ki 3`). Historical Stage 1/1.1 manifests are preserved untouched for provenance; legacy `qseq,tseq` alignments and unversioned derived G4 caches (`candidate_binding_sites.json`, `candidate_leakage_pre_lit.json`, `leakage_final.json`) are now strictly rejected (fail-closed), and `G4_TIER_A_STRICT` remains **`BLOCKED`** under both definitions.

### `P1-02` & `P1-03` — G6 Orthogonal `ligand_instance_not_one` Reclassification (1,012 Entries + 3D `<= 5.0 Å` Proximity)
- Removed early `if other_nonpoly: return out` shortcut in `classify_lini_record` and decomposed co-occurring nonpolymers orthogonally across all 1,012 cached entries and their cached mmCIFs (`missing_cif_count = 0`).
- Evidence: [step11_stage1_2_g6_orthogonal_lini_audit.json](file:///home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step11_stage1_2_g6_orthogonal_lini_audit.json):
  - Symmetric geometry without other nonpolymer (previous Stage 1.1 subset): **`128`**
  - Symmetric geometry **with** other nonpolymer (newly surfaced orthogonal subset): **`529`**
  - **Total symmetric homomultimer geometry**: **`657 / 1,012` (64.9%)**; non-symmetric: **`355 / 1,012` (35.1%)**.
  - Nonpolymer breakdown of the **529** additional symmetric entries:
    - `has_solvent_or_buffer`: **426** (`solvent_or_buffer_only`: **152**)
    - `has_metal_ion`: **289**
    - `has_cofactor_or_nucleotide`: **154**
    - `has_other_unclassified_nonpoly`: **93**
  - **Real 3D `<= 5.0 Å` ligand-contact cross-tabulation** across all 529 cached mmCIFs (`pooled_chosen_ligand_heavy_atoms_not_per_pocket`, `missing_cif_count = 0`):
    - **Mutually exclusive `<= 5.0 Å` buckets (sum = 529)**:
      - Other nonpolymer `<= 5.0 Å` contact not detected: **229** (`100` whole-structure solvent/buffer-only + `129` with distal non-solvent nonpolymer)
      - Only solvent/buffer detected within `<= 5.0 Å`: **84** (`52` whole-structure solvent/buffer-only + `32` with distal non-solvent nonpolymer)
      - Solvent/buffer + other nonpolymer both within `<= 5.0 Å`: **68**
      - Only non-solvent other nonpolymer within `<= 5.0 Å`: **148**
    - **Non-overlapping unique candidate review pools**:
      - `no_other_nonpoly_within_5A`: **229**
      - `no_other_nonpoly_within_5A` ∪ whole-structure solvent/buffer-only (`152`, of which `100` overlap with the `229`): **281**
      - `no_other_nonpoly_within_5A` (`229`) + `only_solvent_or_buffer_within_5A` (`84`): **313** (recommended priority feasibility review denominator)
    - **Precision boundary**: `no_other_nonpoly_within_5A` means no non-water other nonpolymer heavy atom was detected within `5.0 Å` of pooled chosen-ligand heavy atoms; it does **not** certify absence of allosteric/electrostatic interference.
  - **Honest qualification boundary**: PoseBusters validity and leakage clearance of the 529 (and priority 313) entries are **`UNKNOWN_SEPARATE_SCOPE`**; `Sealed-R5 >= 150` achievability remains **`UNKNOWN`** until a separate audited evaluation is approved.

---

## 3. Honest Gate & Reproducibility Matrix

| Gate / Audit Dimension | Stage 1.2 Verdict | Note |
|---|---|---|
| `GOVERNANCE_FAIL_CLOSED` | **PASS** | All P0-01..P0-04 counterexamples fail closed identically across canonical & caller entry points |
| `G4_PROMOTION_GATE_LOGIC` | **PASS** | `{"Kd","Ki"}` only, `min_eval_n >= 200` hard floor, unique-group cross-check |
| `G4_SPLIT_VALIDATOR_INTEGRITY` | **PASS** | Rejects 142-row duplicates, 0-row empty inputs, missing/extra `expected_group_ids` |
| `G6_EVIDENCE_INTEGRITY_LOGIC` | **PASS** | Single canonical evaluator; `UNKNOWN`/`FAIL`/conflicts/unverified `SEALED` -> `BLOCKED` |
| `G4_PRIOR_SPAN_COVERAGE_UNIFICATION` | **PASS** | `531 -> 517 (-14)` hits; `71` clean denominator invariant |
| `CACHE_REPLAY` | **PASS** | Deterministic replay over cached Stage 1/1.1 intermediates |
| `END_TO_END_REPRODUCIBILITY` | **NOT_VERIFIED** | Fresh from-scratch rebuild from raw RCSB downloads not re-executed |
| `G4_TIER_A_STRICT` (Real Data) | **BLOCKED** | BindingDB Articles snapshot still below `N >= 200` Tier-A eval & `PARTIAL_3D_SITE_UNVERIFIED` |
| `G6_SEALED_R5_LOCK1` (Real Vault) | **BLOCKED** | `locked_v1/` absent; clean cluster count below 150 |
| `G6_EXPANSION_FEASIBILITY` | **PARTIAL_529_SYMMETRIC_UNAUDITED** | 529 additional symmetric entries identified (229 distal `> 5 Å`); PB/leakage unaudited |
| `RR7_HISTORICAL_AUDIT` | **FAIL_UNRESOLVED_ROOT_CAUSE** | `597` span-verified pairs; root cause across binding vs auxiliary chains remains open |
| `STAGE2_TRAINING_AUTHORIZED` | **`false`** | All 5 `claim_flags = false` |
