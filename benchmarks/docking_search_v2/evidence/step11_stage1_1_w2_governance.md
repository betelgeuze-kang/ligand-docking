# Step 11 Stage 1.1 W2 — Governance Functions & Adversarial Regression Evidence

- **Schema:** `betelgeuze.step11_stage1_1_w2_governance/1.0.0`
- **Stage:** `STEP11_STAGE1_1_REMEDIATION_ONLY`
- **Worker:** w2-api-ops (branch `w2/step11-stage1-1-governance`, worktree `.worktrees/step6-wave1-w2`)
- **Base SHA (Stage 1 integrated):** `5c5f2cd2886a65daba54ff5ed491f090d33a4410`
- **Day-0 commit:** `e60d50720085af3383709285f4a5e9303fa88fa1`
- **Worker code+tests commit SHA:** `175fd8e8fe51babe6e34ef3322cabfb7c136403a`
- **Evidence commit note:** Evidence JSON/MD committed separately after the code+tests commit; `worker_commit_sha` is the exact code+tests commit SHA.
- **Frozen contract (unchanged):** `benchmarks/docking_search_v2/evidence/step11_stage1_1_contract.{json,md}` (`betelgeuze.step11_stage1_1_contract/1.0.0`, JSON SHA-256 `431a62647869a6e2cbf4bc4cc883c37106296cd14e437047a122246fdd56ef3a`, MD SHA-256 `673487cf92fa7f24ade18935266aeacf2efa3f4322d40ec974be40138719f7b0`)
- **Shared core (unchanged):** `benchmarks/docking_search_v2/step11_sequence_alignment_core.py` SHA-256 `0495ca7c795fe3f94f89b41eeaf88215553d97b30c93a23ebebeb1b29d707212` (matches contract)
- **Claim flags:** `claim_safe=false`, `calibrated=false`, `scientifically_validated=false`, `scientific_validity_green=false`, `product_qualified=false`

## Files owned (exclusive ownership)

Modified (existing owned files):
- `benchmarks/docking_search_v2/step11_data_governance.py`
- `tests/unit/test_step11_stage1_w2_governance.py`

Created (owned files):
- `tests/unit/test_step11_stage1_1_adversarial_regression.py`
- `benchmarks/docking_search_v2/evidence/step11_stage1_1_w2_governance.json`
- `benchmarks/docking_search_v2/evidence/step11_stage1_1_w2_governance.md`

No other files were edited. Original Stage 1 manifest/W3 evidence, core, contract, w1/w3 files, protected paths, workflows, rescorer R4, Rust/native, frozen physics, and `betelgeuze_product/version.py` (`v0.13.0-beta`) are untouched.

## Governance functions implemented (`step11_data_governance.py`, pure stdlib + shared core, zero-Torch/RDKit)

All three frozen functions are imported via `step11_sequence_alignment_core` and exported in `__all__`. Existing Stage-1 governance functions remain intact (all 60 existing tests still pass).

### 1. `verify_unified_split_independence(records, *, sequence_edges, site_edges, ligand_tanimoto_edges, min_tanimoto=0.85) -> dict`

- Required record fields: `group_id` non-empty str; `split` in `train/dev/calibration/independent_eval`; `verified_pdb_ids` list[str] (may be empty); `ligand_inchikey` non-empty str; `target_sequence_hashes` list[str] (fallback `target_seq_sha256` str). Missing/invalid required fields => fail-closed `record_schema_violation`, `pass=False`.
- Optional fields: `tier`/`assay_type` context in details; `ligand_canonical_smiles` exact-overlap checked when present, absent/blank counted in `counts_by_type.records_without_canonical_smiles` (not a violation); `binding_site_sequence_hashes` optional auto-union site nodes.
- Checks run globally across EVERY unordered split pair, all tiers and assays (never split per tier/assay):
  - `pdb_id_overlap` (per PDB ID per split pair; normalized case/whitespace)
  - `ligand_exact_inchikey_overlap` (per InChIKey per split pair)
  - `ligand_exact_canonical_smiles_overlap` (per present SMILES per split pair)
  - `ligand_ecfp4_tanimoto_overlap` (supplied edges with `tanimoto >= min_tanimoto` crossing splits)
  - `sequence_component_overlap` (components via `core.build_connected_components` over records unioned by shared `target_sequence_hashes` + `sequence_edges`; split-spanning component => one violation per split pair present; catches cross-tier/cross-assay cluster movement)
  - `binding_site_overlap` (components over shared `binding_site_sequence_hashes` + `site_edges`; split-spanning => violation per split pair)
  - `group_id_split_conflict` (same `group_id` in different splits)
  - `record_schema_violation` / `unresolved_edge_violation` fail-closed on malformed records/edges, unresolved endpoints, invalid/missing tanimoto; malformed inputs never crash.
- Edges: pairs or `{source,target}` mappings (sequence/site); ligand Tanimoto mappings `{source,target,tanimoto}` or tuples `(a,b,tanimoto)`. Nodes resolve via `group_id`, target sequence hashes (+ binding-site hashes for site edges; ligand InChIKey for Tanimoto edges). Invalid `min_tanimoto` (bool/non-numeric/non-finite/outside [0,1]) raises `GovernanceError` (subclass of `ValueError`).
- Return keys: `pass`, `violations`, `counts_by_type`, `split_pairs`, `claim_flags` (all False). Violations deterministically sorted; each has `type`, `split_a`, `split_b` (canonical `SPLIT_NAMES` order), `details`. `counts_by_type` keys: `records_checked`, `splits_present`, `split_pairs_checked`, `pdb_id_overlap`, `ligand_exact_inchikey_overlap`, `ligand_exact_canonical_smiles_overlap`, `ligand_ecfp4_tanimoto_overlap`, `sequence_component_overlap`, `binding_site_overlap`, `group_id_split_conflict`, `record_schema_violation`, `unresolved_edge_violation`, `records_without_canonical_smiles`, `violations_total`.

### 2. `evaluate_g4_promotion_gate(*, license_result, mmseqs_attestation, leakage_audit_result, unified_split_audit, binding_site_coverage_status, tier_a_eval_counts, min_eval_n=200) -> dict`

Dynamic fail-closed gate — PASS requires all nine checks True (no hardcoded True):
`license_cleared`, `license_rejected_leaked_zero`, `mmseqs_attestation_ok`, `leakage_audit_executed`, `retained_leakage_zero`, `unified_split_audit_pass`, `unified_split_violations_zero`, `binding_site_coverage_verified_3d_complete`, `tier_a_eval_min_n_met`.

- Strict conditions: Mapping + `is True` for cleared/ok/executed/pass; strict-int (not bool) `rejected_leaked == 0` and `retained_violations == 0`; violations must be an empty list; binding status exactly `VERIFIED_3D_COMPLETE`; non-empty Mapping str -> strict int >=0 with max >= strict-int `min_eval_n >= 0`.
- Return keys: `gate="G4_TIER_A_STRICT"`, `verdict`, `G4_TIER_A_STRICT`, `G4_TIER_A_STRICT_PASS`, `passed`, `failed_checks` (ordered stable codes), `blocking_reasons`, `checks` (exact 9 keys), `binding_site_coverage_status` (verbatim), `tier_a_eval_counts` (dict copy or {}), `max_tier_a_eval_count` (int/None), `min_eval_n` (int), `unified_split_violations_count` (int/None), `claim_flags` all False.
- Stable failed codes: `license_not_cleared`, `license_rejected_leaked_nonzero`, `mmseqs_attestation_not_ok`, `leakage_audit_not_executed`, `retained_leakage_nonzero`, `unified_split_audit_not_pass`, `unified_split_violations_present`, `binding_site_coverage_not_verified_3d_complete`, `tier_a_eval_min_n_not_met`.
- Missing/malformed/wrong-type inputs fail closed with check=False/BLOCKED and never raise for absent mapping keys.

### 3. `evaluate_g6_evidence_integrity(evidence) -> dict`

- Required top-level fields: `status`, `vault`, `runs`, `claim_flags`; missing/None listed sorted in `missing_fields`, status BLOCKED. Non-mapping evidence reports all four missing, BLOCKED.
- Required run keys: `docking_runs_executed`, `model_inferences_executed`, `rmsd_evaluations_executed`. Missing key => `"UNKNOWN"` string (never 0), key in `missing_runs_keys`, `runs_verified=False`, status BLOCKED. Present values must be strict int (not bool) == 0; non-int/bool normalized to `"UNKNOWN"`; nonzero int preserved; `runs_verified=False`, status BLOCKED.
- `claim_flags` must be Mapping with all five keys each strict bool False; empty/partial/True/non-bool => `claim_flags_all_false=False` with sorted `claim_flags_missing_keys`/`claim_flags_invalid_keys`, status BLOCKED.
- `locked_v1_exists` derived fail-closed bool from top-level else `vault` (missing/non-bool => False). `lock_state` = non-empty evidence string else `LOCK1_NOT_SEALED_BLOCKED` when locked_v1_exists False else `UNKNOWN`. Status is SEALED only if `integrity_ok AND evidence.status != "BLOCKED" AND locked_v1_exists is True`; Stage 1 outputs are BLOCKED.
- Return keys: `ok`, `integrity_ok`, `status`, `blocked`, `lock_state`, `missing_fields`, `runs`, `missing_runs_keys`, `runs_verified`, `claim_flags`, `claim_flags_all_false`, `claim_flags_missing_keys`, `claim_flags_invalid_keys`, `locked_v1_exists`, `issues`, plus the five claim flags False.
- On real Stage 1 W3 evidence: runs all 0, `claim_flags_all_false=True`, `integrity_ok=True`, `status="BLOCKED"`, `lock_state="LOCK1_NOT_SEALED_BLOCKED"`, `locked_v1_exists=False`.

## Adversarial regression mapping

File: `tests/unit/test_step11_stage1_1_adversarial_regression.py` (30 test functions including parametrizations; pure stdlib, temp fixtures only).

| Item | Test function(s) |
|---|---|
| P0-01a | `test_p0_01a_same_ligand_inchikey_across_splits_blocks_g4` |
| P0-01b | `test_p0_01b_cross_tier_assay_shared_sequence_hash_fails`, `test_p0_01b_cross_tier_assay_explicit_sequence_edge_fails` |
| P0-01c | `test_p0_01c_ecfp4_tanimoto_threshold_across_splits`, `test_p0_01c_invalid_min_tanimoto_fails_closed`, `test_p0_01c_invalid_or_unresolved_tanimoto_edge_fails_closed`, `test_p0_01c_end_to_end_g4_gate_rejects_tanimoto_overlap` |
| P0-01d | `test_p0_01d_v1_manifest_detects_historical_violations`, `test_p0_01d_v1_real_cross_split_ecfp4_edges_detected`, `test_p0_01d_synthetic_binding_site_overlap_across_splits`, `test_p0_01d_v2_manifest_passes_with_zero_violations` |
| P0-02 | `test_p0_02_g4_gate_dynamic_pass_sanity`, `test_p0_02_g4_gate_single_toggle_blocks`, `test_p0_02_g4_gate_malformed_inputs_fail_closed_without_raising` |
| P0-03 | `test_p0_03_gap_inflated_alignment_rejected_by_span_predicate`, `test_p0_03_missing_spans_fail_closed`, `test_p0_03_invalid_spans_raise_alignment_span_error` |
| P1-01 | `test_p1_01_g4_module_reexports_core_symbols`, `test_p1_01_g6_builder_reexports_core_symbols`, `test_p1_01_g6_pipeline_reexports_core_symbols`, `test_p1_01_g4_and_g6_identical_coverage_cluster_outputs` |
| P1-03 | `test_p1_03_g6_counts_recompute_dynamically_from_raw_inputs` |
| P1-04 | `test_p1_04_g6_missing_runs_reports_unknown_not_zero`, `test_p1_04_g6_claim_flags_fail_closed`, `test_p1_04_g6_missing_top_level_fields_and_non_mapping`, `test_p1_04_g6_run_values_strict_int_zero_only`, `test_p1_04_g6_real_stage1_w3_evidence`, `test_p1_04_g6_sealed_only_when_integrity_status_and_lock_all_true`, `test_p1_04_g6_builder_summarize_blocked_status_agrees` |
| Pure stdlib | `test_governance_and_core_pure_stdlib_zero_torch_zero_rdkit` |

Conditional skips in the pre-merge worktree (all run non-skipped on merged main): v2 unified manifest absent (1), updated G4/G6 modules old/absent (4), updated G6 pipeline absent for P1-03 (1), updated G6 builder absent for P1-04 equivalence (1).

Historical v1 manifest check (71 raw records, no edges): `pass=False`, `violations_total=7` — 1 `pdb_id_overlap` (`3h0a`, train vs independent_eval), 3 `ligand_exact_inchikey_overlap` (`CSFKTRORRCGDRY-XLIONFOSSA-N`, `ZWYPXJQSZOXLSP-NQIIRXRSSA-N`, `YNZFFALZMRAPHQ-SYYKKAFVSA-N`), 3 `sequence_component_overlap` (shared hashes across train/independent_eval), 71 records without canonical smiles. Real cached `candidate_deduped.json` ECFP4 fingerprints yield 4 cross-split Tanimoto >=0.85 edges, all detected as additional `ligand_ecfp4_tanimoto_overlap` violations (still `pass=False`).

## Tests and checks (worktree)

- `python3 -m pytest -q tests/unit/test_step11_stage1_w2_governance.py`: **70 passed** (60 existing preserved + 10 new contract tests)
- `python3 -m pytest -q tests/unit/test_step11_stage1_1_adversarial_regression.py`: **102 passed, 7 skipped**
- Combined targeted: **172 passed, 7 skipped**
- `python3 -m pytest -q tests/unit/test_step11_stage1_*.py`: **185 passed, 8 skipped**
- `python3 -m ruff check benchmarks/docking_search_v2/step11_data_governance.py tests/unit/test_step11_stage1_w2_governance.py tests/unit/test_step11_stage1_1_adversarial_regression.py`: **All checks passed**
- `git diff --check`: **clean**
- Full `python3 -m pytest -q` was invoked; collection is interrupted by 73 pre-existing missing-module collection errors in the worktree baseline (`betelgeuze_ai_md`, `betelgeuze_cameo`, `run_refinement`, etc.) unrelated to w2 files. All Step 11 Stage 1/1.1 unit tests pass.
- Zero-Torch/RDKit probe: governance + core import in subprocess with `sys.modules['torch']=None` and `sys.modules['rdkit']=None`; all three functions execute; AST import whitelist confirms stdlib + core only; torch/rdkit remain `None`.

## Prohibited-edit / hygiene proof

- `git diff --name-only e60d507..175fd8e8f` (day0 -> worker code commit) returns exactly the 3 w2-owned code/test files:
  `benchmarks/docking_search_v2/step11_data_governance.py`, `tests/unit/test_step11_stage1_1_adversarial_regression.py`, `tests/unit/test_step11_stage1_w2_governance.py`.
- `git diff --name-only 5c5f2cd..175fd8e8f` (Stage-1 base -> code commit) returns those 3 plus the frozen Day-0 coordinator files (`step11_sequence_alignment_core.py`, contract JSON/MD), byte-identical to day0.
- Prohibited path diff (rescorer R4, `rust_engine_v2`, `native`, `.github/workflows`, `betelgeuze_product/version.py`, original Stage-1 manifest/W3 evidence) is empty; version remains `v0.13.0-beta`; `locked_v1` absent.
- No raw data/binaries in git; tests use temp-directory fixtures only; no network/downloads; GPU jobs 0; training/docking/inference/RMSD/sealing runs 0; no push/PR/tag; Stage 2 not started; all claim flags False.
