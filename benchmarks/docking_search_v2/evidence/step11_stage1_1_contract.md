# Step 11 Stage 1.1 — Day-0 Shared Alignment Core & Governance Contract (Frozen)

- **Stage:** `STEP11_STAGE1_1_REMEDIATION_ONLY` (hard stop after Stage 1.1 scorecard)
- **Base commit (local main after Stage 1):** `5c5f2cd2886a65daba54ff5ed491f090d33a4410`
- **Stage 1 frozen contract:** `93bece17f` (`step11_stage1_g4_g6_contract.{json,md}`, untouched)
- **Claim flags:** all five explicit `False` (`claim_safe`, `calibrated`, `scientifically_validated`, `scientific_validity_green`, `product_qualified`)
- **Prohibitions:** zero GPU jobs / training / R4.1; zero Sealed-R5 docking, rescoring, inference, RMSD, or vault sealing (`locked_v1/` stays absent); zero threshold/protocol weakening and zero `-e_v040` surrogate fallback; zero edits to rescorer R4, Rust/native, frozen physics, protected paths, workflows, or `version.py`; no push/PR/tag/Stage 2; original Stage 1 splits manifest preserved untouched; reuse existing caches only (no new downloads).
- **Resource caps:** CPU <= 16T total, RAM <= 20 GiB, disk free >= 25 GiB, GPU = 0; Zero-Torch runtime.

## Day-0 shared core (single source of truth)

`benchmarks/docking_search_v2/step11_sequence_alignment_core.py` (Zero-Torch, pure stdlib; schema `betelgeuze.step11_stage1_1_sequence_alignment_core/1.0.0`; SHA-256 recorded in contract JSON). w1, w2, and w3 MUST import this module; no pipeline may re-implement coverage or clustering semantics.

### 1. Canonical MMseqs2 parser

- Explicit canonical column list: `query, target, fident, alnlen, mismatch, gapopen, qstart, qend, tstart, tend, evalue, bits, qlen, tlen`.
- `parse_mmseqs_file(path, *, columns=None, strict=True)` / `parse_mmseqs_rows(rows, *, columns=None, strict=True)` / `parse_mmseqs_m8` return normalized hit dicts.
- Header line (`query<TAB>target...`) is detected and used as explicit columns; otherwise exact layout detection supports:
  1. **canonical 14**: explicit column list above;
  2. **legacy align 12** (`query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits`) — G4/RR7 raw `search.m8`;
  3. **legacy align + alignment 14** (layout 2 plus `qseq,tseq`) — G4 aligned search;
  4. **classic m8 12** (`query,target,fident,alnlen,mismatch,gapopen,qstart,...`, no `qlen/tlen`) — span length validated, coverage `UNKNOWN`;
  5. **legacy length-only 7** (`query,target,fident,alnlen,qlen,tlen,evalue`) — G6 raw `mm_*.tsv`, no spans.
- **Exact fallback when raw file lacks `qstart/qend/tstart/tend`:** parsed hits carry `has_span=False`, `query_span_coverage=None`, `target_span_coverage=None`, `coverage_basis="unavailable_missing_span"`; legacy `alnlen_query_ratio`/`alnlen_target_ratio`/`alnlen_ratio` remain diagnostic only; `is_full_chain_hit` returns `False` fail-closed (never falls back to `alnlen/seq_len`); `is_local_hit` still works. For span-aware full-chain clustering on G6, use a span-bearing alignment generated from the existing cached FASTA with the existing MMseqs2 binary (no new data/downloads), while also parsing raw `mm_self.tsv` for the local definition.
- Invalid fident/length/span values raise `MmseqsFormatError` / `AlignmentSpanError` (`strict=True`).

### 2. Span-based coverage (P0-03)

- `aligned_span(start, end, seq_len=None) = abs(int(end) - int(start)) + 1`; raises `AlignmentSpanError` if `start <= 0`, `end <= 0`, non-integer/boolean, or `seq_len` supplied with `seq_len <= 0` or `span > seq_len`.
- `span_coverage(start, end, seq_len) = aligned_span / seq_len` (requires positive `seq_len`).
- `query_span_coverage = aligned_span(qstart, qend, qlen) / qlen`; `target_span_coverage = aligned_span(tstart, tend, tlen) / tlen`.
- `alnlen_ratio = alnlen_query_ratio = alnlen/qlen` and `alnlen_target_ratio = alnlen/tlen` are **only** diagnostic comparison fields and are never used for canonical decisions. `is_legacy_alnlen_full_chain_hit` exists solely to report legacy traces (RR7 611 vs 597).

### 3. Canonical predicates (used identically by G4 and G6)

- `is_full_chain_hit(hit, min_fident=0.30, min_cov=0.80)` => `fident >= min_fident and query_span_coverage >= min_cov and target_span_coverage >= min_cov`; fail-closed `False` on missing/invalid span metadata. Gap-inflated example `qlen=100, alnlen=85, qstart=1, qend=75` has `alnlen/qlen=0.85` but span `75/100=0.75` => `False`.
- `is_local_hit(hit, min_fident=0.30)` => `fident >= min_fident`.

### 4. Components and multi-modal edge builder (P0-01 / P1-01)

- `build_connected_components(nodes, edges)` => `{"components": sorted list[list[str]], "components_by_id": {comp_<sha256[:16]>: members}, "node_to_component": {...}, "component_count", "edge_count"}`; edges are `(a,b)` or `{source,target}`; undeclared endpoints fail closed with `ValueError`. Deterministic root = lexicographically smallest node; component id = `comp_` + `sha256("|".join(sorted(members)))[:16]`.
- `build_multimodal_components(nodes, typed_edges)` accepts typed edges `sequence_full_chain`, `binding_site`, `ligand_exact_inchikey`, `ligand_exact_smiles`, `ligand_ecfp4_tanimoto` as mappings `{edge_type, source, target, ...metadata}` or 3-tuples `(edge_type, source, target)`; unknown type/node fails closed; returns component result plus `edge_audit` (with `edge_index`, `self_loop`, preserved metadata) and `edge_counts_by_type` (all 5 keys).

## Frozen governance signatures (w2 implements; w1/w3/Coordinator call)

Module: `benchmarks/docking_search_v2/step11_data_governance.py` (pure stdlib + core import).

### A. `verify_unified_split_independence(records, *, sequence_edges, site_edges, ligand_tanimoto_edges, min_tanimoto=0.85)`

- **records**: sequence of mappings with required `group_id`, `split` in `{train, dev, calibration, independent_eval}`, `verified_pdb_ids` (list, may be empty), `ligand_inchikey` (non-empty str), `target_sequence_hashes` (list; fallback `target_seq_sha256`); optional `tier`, `assay_type`, `ligand_canonical_smiles`, `binding_site_sequence_hashes`. Missing required fields => fail-closed `record_schema_violation` and `pass=False`. Missing optional canonical SMILES is counted (`counts_by_type.records_without_canonical_smiles`), not itself a violation.
- **sequence_edges / site_edges**: iterable of `(a,b)` pairs or `{source,target}` mappings; nodes resolve against `group_id`, `target_sequence_hashes`, and (for site edges) `binding_site_sequence_hashes`. Undeclared/unresolved endpoints => fail-closed `unresolved_edge_violation`. Components are built across ALL records across all tiers and assays (using core components over records unioned by shared sequence/site hashes + edges).
- **ligand_tanimoto_edges**: mappings `{source, target, tanimoto}` or tuples `(a,b,tanimoto)`; endpoints resolve by `group_id` or `ligand_inchikey`; any edge with `tanimoto >= min_tanimoto` whose endpoint records span different splits => `ligand_ecfp4_tanimoto_overlap`; invalid/missing tanimoto or unresolved endpoints fail closed.
- Checks EVERY unordered split pair over ALL records across all tiers and assays:
  1. `pdb_id_overlap` (per overlapping PDB ID per split pair),
  2. `ligand_exact_inchikey_overlap` (per InChIKey per split pair),
  3. `ligand_exact_canonical_smiles_overlap` (per present SMILES per split pair),
  4. `ligand_ecfp4_tanimoto_overlap` (supplied ECFP4 edges >= min_tanimoto crossing splits),
  5. `sequence_component_overlap` (component spanning >1 split => violation per split pair present; catches cross-tier/cross-assay cluster movement),
  6. `binding_site_overlap` (site component spanning >1 split => violation per split pair present),
  7. `group_id_split_conflict` (same group_id assigned to different splits).
- **Return**: `{"pass": bool, "violations": sorted list[dict], "counts_by_type": {...}, "split_pairs": [...], "claim_flags": all False}`; each violation has `type`, `split_a`, `split_b` (canonical `SPLIT_NAMES` order), and `details` (group IDs + PDB/IK/SMILES/component/edge/tier/assay context). Required `counts_by_type` keys: `records_checked`, `splits_present`, `split_pairs_checked`, `pdb_id_overlap`, `ligand_exact_inchikey_overlap`, `ligand_exact_canonical_smiles_overlap`, `ligand_ecfp4_tanimoto_overlap`, `sequence_component_overlap`, `binding_site_overlap`, `group_id_split_conflict`, `record_schema_violation`, `unresolved_edge_violation`, `records_without_canonical_smiles`, `violations_total`.

### B. `evaluate_g4_promotion_gate(*, license_result, mmseqs_attestation, leakage_audit_result, unified_split_audit, binding_site_coverage_status, tier_a_eval_counts, min_eval_n=200)`

Dynamic fail-closed gate — NO hardcoded `True`/`PASS`. PASS requires ALL:

1. `license_result["cleared"] is True` and `license_result["rejected_leaked"]` is strict int `0`;
2. `mmseqs_attestation["ok"] is True`;
3. `leakage_audit_result["executed"] is True` and `leakage_audit_result["retained_violations"]` is strict int `0`;
4. `unified_split_audit["pass"] is True` and `unified_split_audit["violations"]` is a list of length 0;
5. `binding_site_coverage_status == "VERIFIED_3D_COMPLETE"` exactly (`"UNKNOWN"` / `"PARTIAL_3D_SITE_UNVERIFIED"` / missing => BLOCKED);
6. non-empty `tier_a_eval_counts` mapping of str -> strict int >= 0 with `max(values) >= min_eval_n` (strict int >= 0).

**Return**: `gate="G4_TIER_A_STRICT"`, `verdict` / `G4_TIER_A_STRICT` in `{"PASS","BLOCKED"}`, `G4_TIER_A_STRICT_PASS`/`passed` dynamic bool, `failed_checks` ordered list of codes (`license_not_cleared`, `license_rejected_leaked_nonzero`, `mmseqs_attestation_not_ok`, `leakage_audit_not_executed`, `retained_leakage_nonzero`, `unified_split_audit_not_pass`, `unified_split_violations_present`, `binding_site_coverage_not_verified_3d_complete`, `tier_a_eval_min_n_not_met`), `blocking_reasons`, `checks` dict (keys `license_cleared`, `license_rejected_leaked_zero`, `mmseqs_attestation_ok`, `leakage_audit_executed`, `retained_leakage_zero`, `unified_split_audit_pass`, `unified_split_violations_zero`, `binding_site_coverage_verified_3d_complete`, `tier_a_eval_min_n_met`), `binding_site_coverage_status`, `tier_a_eval_counts`, `max_tier_a_eval_count`, `min_eval_n`, `unified_split_violations_count`, `claim_flags` all False. Missing/malformed inputs yield check False + BLOCKED, never an exception for absent keys.

### C. `evaluate_g6_evidence_integrity(evidence)`

Fail-closed integrity evaluator:

- Required top-level fields: `status`, `vault`, `runs`, `claim_flags`; missing/None listed in `missing_fields` and `status="BLOCKED"`.
- Runs keys required: `docking_runs_executed`, `model_inferences_executed`, `rmsd_evaluations_executed`. Missing key => value `"UNKNOWN"` (string, NOT 0), included in `missing_runs_keys`, `runs_verified=False`, `status="BLOCKED"`. Present values must be strict `int` (not bool) equal `0`; otherwise `runs_verified=False` and `status="BLOCKED"`.
- Claim flags required: the 5 keys above, each explicitly `type(v) is bool and v is False`. Empty/partial mapping or any True/non-bool => `claim_flags_all_false=False`, keys recorded in `claim_flags_missing_keys` / `claim_flags_invalid_keys`, `status="BLOCKED"`.
- `locked_v1_exists` derived fail-closed (top-level or `vault.locked_v1_exists` must be bool; otherwise False). `status` is `"BLOCKED"` unless `integrity_ok` AND evidence status != `"BLOCKED"` AND `locked_v1_exists is True`; all Stage 1 outputs are `"BLOCKED"`.
- **Return keys**: `ok` (== `integrity_ok`), `integrity_ok`, `status`, `blocked`, `lock_state` (evidence string, else `LOCK1_NOT_SEALED_BLOCKED` when locked_v1 exists is False, else `UNKNOWN`), `missing_fields`, `runs`, `missing_runs_keys`, `runs_verified`, `claim_flags`, `claim_flags_all_false`, `claim_flags_missing_keys`, `claim_flags_invalid_keys`, `locked_v1_exists`, `issues`, plus five claim flags False.

### D. G6 builder `summarize_blocked_status(evidence)` equivalence

`step11_g6_sealed_r5_builder.py::summarize_blocked_status` MUST implement the same fail-closed semantics and return keys: `status`, `blocked`, `runs` (missing key => `"UNKNOWN"`), `missing_runs_keys`, `runs_verified`, `claim_flags`, `claim_flags_all_false`, `claim_flags_missing_keys`, `claim_flags_invalid_keys`, `missing_fields`, `locked_v1_exists`, `lock_state`, `integrity_ok`, and five claim flags False. Missing runs key or empty/partial `claim_flags` => `status="BLOCKED"`, `claim_flags_all_false=False` (where applicable).

## Worker ownership / merge

- w1-io-physics (`w1/step11-stage1-1-g4`, worktree `.worktrees/step6-wave1-w1`): G4 pipeline + Stage 1.1 qualification/RR7/unified v2 splits evidence + w1 test.
- w2-api-ops (`w2/step11-stage1-1-governance`, worktree `.worktrees/step6-wave1-w2`): governance module + adversarial regression + governance tests/evidence.
- w3-viewer-native (`w3/step11-stage1-1-g6`, worktree `.worktrees/step6-wave1-w3`): G6 builder + version-controlled pipeline + repro/expansion evidence + w3 test.
- Merge order `w2 -> w1 -> w3` into local `main` (expected 0 conflicts); all 3 workers remain alive after Stage 1.1; no push/PR/tag/Stage 2. Coordinator owns core, this contract, and final scorecard.


## Addendum — cross-worker test hooks (frozen)

- **Module-level core re-exports (P1-01):** `step11_g4_bindingdb_pipeline.py` and both `step11_g6_sealed_r5_builder.py` / `step11_g6_sealed_r5_pipeline.py` MUST import directly from `step11_sequence_alignment_core` at module level and expose the exact symbols `parse_mmseqs_file`, `parse_mmseqs_rows`, `aligned_span`, `span_coverage`, `is_full_chain_hit`, `is_local_hit`, `build_connected_components`, `build_multimodal_components` (same function objects). The adversarial P1-01 regression feeds identical raw `.m8` input through both modules and requires identical coverage/cluster outputs.
- **W3 pipeline public API:** `benchmarks/docking_search_v2/step11_g6_sealed_r5_pipeline.py` MUST expose:
  - `build_g6_evidence(cache_root, vault_root, *, worker_commit_sha="", generated_at_utc=None) -> dict` — loads only raw cached inputs under `cache_root` (no derived `final_summary.json`/`leakage_analysis2.json`/`global_clean.json` as ground truth), computes every funnel/leakage/clean/verdict/count dynamically, zero network/docking/inference/RMSD/sealing, no hardcoded outcome literals.
  - `summarize_g6_counts_from_raw(*, structural_filter_entries, pb_entries, query_candidates, self_edges=(), node_ids=()) -> dict` — returns `structural_filter_counts`, `posebusters_counts` (dicts counting status/reason values from the given entry lists), `n_query_candidates`, `self_cluster_count`, `largest_cluster` (the last two via `core.build_connected_components`); all values dynamic. Synthetic-input tests (P1-03) call this with varying entry/cluster counts and require outputs to change.
  - Optional `write_g6_evidence(...)` helper for atomic JSON/MD output.
