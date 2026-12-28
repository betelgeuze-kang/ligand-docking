# Stage 2.5.6 W2 W3 Column Contract

- schema_id: `betelgeuze.step11_stage2_5_6_w2_w3_column_contract/1.0.0`
- panel_id: `stage2_5_6_w2_independent_ambiguity_cross_target_v1`
- pre_registration_commit: `4da9645015788d526658416db2e7c92f1bfa4626`
- pre_registration_sha256: `f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0`
- protocol_sha256: `8a79c70ce845d87fe9b14ee8e7daa4d51a04ccaed8aa2d9be3e8876bf1bb198e`
- composite_key: `panel_id, pair_id, pair_position_id`
- site_key_format: `PDB|model_index|auth_asym_id|label_asym_id|CCD|auth_seq_id|ins_code|altloc_set`

## Required W3 position columns

|column|
|---|
|`panel_id`|
|`pair_id`|
|`pair_position_id`|
|`query_site_key`|
|`reference_site_key`|
|`query_pdb`|
|`reference_pdb`|
|`query_target_ligand_ccd`|
|`reference_target_ligand_ccd`|
|`position_status`|
|`position_primary_call`|
|`position_observed_call`|
|`position_reason`|
|`pair_observed_call`|
|`gate_pass`|
|`frozen_baseline_preserved`|

## All position columns

|column|
|---|
|`panel_id`|
|`pair_id`|
|`pair_position_id`|
|`query_site_key`|
|`reference_site_key`|
|`query_pdb`|
|`reference_pdb`|
|`query_target_ligand_ccd`|
|`reference_target_ligand_ccd`|
|`position_status`|
|`position_primary_call`|
|`position_observed_call`|
|`position_reason`|
|`pair_observed_call`|
|`gate_pass`|
|`frozen_baseline_preserved`|
|`site_scope`|
|`selected_for_primary`|
|`query_chain`|
|`reference_chain`|
|`query_site_annotations`|
|`reference_site_annotations`|
|`query_site_instance_id`|
|`reference_site_instance_id`|
|`query_site_altloc`|
|`reference_site_altloc`|
|`query_contact_count`|
|`reference_contact_count`|
|`query_contact_residues`|
|`reference_contact_residues`|
|`query_ligand_heavy_atoms`|
|`reference_ligand_heavy_atoms`|
|`primary_call`|
|`primary_pocket_overlap`|
|`legacy_call`|
|`legacy_pocket_overlap`|
|`n_resolved_ca_pairs`|
|`ca_rmsd_angstrom`|
|`domain_structurally_supported`|
|`alignment_fraction_resolved`|
|`fraction_ca_within_5A`|
|`n_both_contact`|
|`chain_pairing_ambiguous`|
|`unresolved_reason`|

## Pair columns

|column|
|---|
|`panel_id`|
|`pair_id`|
|`group`|
|`pair_type`|
|`query_pdb`|
|`reference_pdb`|
|`query_chain`|
|`reference_chain`|
|`query_sequence_id`|
|`reference_sequence_id`|
|`query_sequence_length`|
|`reference_sequence_length`|
|`query_target_ligand_ccd`|
|`reference_target_ligand_ccd`|
|`query_site_count`|
|`reference_site_count`|
|`site_combinations_total`|
|`site_combinations_evaluated`|
|`selected_site_combination_count`|
|`selected_site_calls`|
|`expected_primary_call`|
|`success_rule_id`|
|`observed_primary_label`|
|`observed_call`|
|`observed_status`|
|`gate_pass`|
|`domain_hit`|
|`alignment_fident`|
|`alignment_alnlen`|
|`alignment_qstart`|
|`alignment_qend`|
|`alignment_tstart`|
|`alignment_tend`|
|`alignment_evalue`|
|`alignment_bits`|
|`alignment_original_rows`|
|`alignment_qualifying_rows`|
|`alignment_extended_rows`|
|`alignment_extended_matching_rows`|
|`selected_max_query_contacts`|
|`selected_max_reference_contacts`|
|`selected_query_contact_residues`|
|`selected_reference_contact_residues`|
|`selected_pocket_overlaps`|
|`selected_ca_rmsd_min`|
|`unresolved_reason`|
|`frozen_baseline_preserved`|

## Frozen compatibility

- `old31_gate_pass`: `27/31 preserved`
- `old31_failed_pair_ids`: `['P_02', 'P_03', 'N_10', 'N_15']`
- `prior17_gate_pass`: `13/17 preserved`
- `prior17_exact_label_matches`: `12/17 preserved`
- `prior17_failed_pair_ids`: `['S_03', 'A_01', 'A_02', 'N_03']`
- `m55_gate_pass`: `15/17 preserved`
- `m55_exact_label_matches`: `13/17 preserved`
- `m55_failed_pair_ids`: `['M55_U01', 'M55_N03']`
- `m55_ambiguity_pairs`: `['M55_A01', 'M55_A02']`
- `m55_ambiguity_structural_pairs`: `['4LUF--4LUH']`
- `m55_ambiguity_cannot_count_as_independent_pair`: `True`
- `new_panel_id_separate`: `True`

## Notes

- This contract defines a new Stage 2.5.6 W2 panel and does not modify the frozen Stage 2.5.4/2.5.5 rows.
- All 88 site combinations are retained in position_results.tsv and all_position_ledger.tsv.
- A row is evaluable by W3 only through its composite position key and original fields; no post-hoc relabeling is permitted.
- This contract is evidence lineage only and is not central approval or authorization for sealed-vault use.
