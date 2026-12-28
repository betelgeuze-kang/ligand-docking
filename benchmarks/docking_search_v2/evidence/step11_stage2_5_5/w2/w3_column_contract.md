# Stage 2.5.5 W2 · W3 패널 열/키 계약

- 패널 ID: `stage2_5_5_w2_independent_multiposition_v1`
- 사전등록 커밋: `0f0bd68e70b773014c40ff54db65a6381bfcd534`
- 사전등록 SHA-256: `0e5daf5238b325b59cf54f610d47606be7395f7ea1591aace096a5614880726a`
- 복합 쌍 키: `['panel_id', 'pair_id']`
- 위치 키: `['query_site_key', 'reference_site_key']`; 위치 ID: `pair_position_id`
- `site_key` 형식: `pdb_id|model_index|auth_asym_id|label_asym_id|ccd|auth_seq_id|ins_code|altloc_set`

## W3 필수 열

```text
panel_id	pair_id	pair_position_id	query_site_key	reference_site_key	query_pdb	reference_pdb	query_target_ligand_ccd	reference_target_ligand_ccd	position_status	position_primary_call	position_observed_call	position_reason	pair_observed_call	gate_pass	frozen_baseline_preserved
```

## 전체 위치 열

```text
panel_id	pair_id	pair_position_id	query_site_key	reference_site_key	query_pdb	reference_pdb	query_target_ligand_ccd	reference_target_ligand_ccd	position_status	position_primary_call	position_observed_call	position_reason	pair_observed_call	gate_pass	frozen_baseline_preserved	site_scope	selected_for_primary	query_chain	reference_chain	query_site_annotations	reference_site_annotations	query_site_instance_id	reference_site_instance_id	query_site_altloc	reference_site_altloc	query_contact_count	reference_contact_count	query_contact_residues	reference_contact_residues	query_ligand_heavy_atoms	reference_ligand_heavy_atoms	primary_call	primary_pocket_overlap	legacy_call	legacy_pocket_overlap	n_resolved_ca_pairs	ca_rmsd_angstrom	domain_structurally_supported	alignment_fraction_resolved	fraction_ca_within_5A	n_both_contact	chain_pairing_ambiguous	unresolved_reason
```

## 전체 쌍 열

```text
panel_id	pair_id	group	pair_type	query_pdb	reference_pdb	query_chain	reference_chain	query_sequence_id	reference_sequence_id	query_sequence_length	reference_sequence_length	query_target_ligand_ccd	reference_target_ligand_ccd	query_site_count	reference_site_count	site_combinations_total	site_combinations_evaluated	selected_site_combination_count	selected_site_calls	expected_primary_call	success_rule_id	observed_primary_label	observed_call	observed_status	gate_pass	domain_hit	alignment_fident	alignment_alnlen	alignment_qstart	alignment_qend	alignment_tstart	alignment_tend	alignment_evalue	alignment_bits	alignment_original_rows	alignment_qualifying_rows	alignment_extended_rows	alignment_extended_matching_rows	selected_max_query_contacts	selected_max_reference_contacts	selected_query_contact_residues	selected_reference_contact_residues	selected_pocket_overlaps	selected_ca_rmsd_min	unresolved_reason	frozen_baseline_preserved
```

## 상태·판정 규칙

- `observed_primary_label` 정의: Pair observed_primary_label equals observed_status when status starts with UNKNOWN (preserving UNKNOWN_AMBIGUOUS_LIGAND_POSITION etc.), otherwise observed_call. Both raw observed_call and observed_status are provided.
- `success_rule_id=exact_expected_call`: PASS iff observed_primary_label equals expected_primary_call exactly.
- `success_rule_id=multiposition_positive_support`: PASS iff all physical site combinations are evaluated, at least one selected site-pair call is SUPPORTED_DOMAIN_POCKET_OVERLAP, and either all selected site-pair calls are identical SUPPORTED_DOMAIN_POCKET_OVERLAP or the pair-level status is UNKNOWN_AMBIGUOUS_LIGAND_POSITION.
- 위치 `position_status` 값:
  - `OK_EVALUATED`: position evaluated by frozen classification (domain/pocket call present).
  - `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`: pair-level/site ambiguity status when selected site-pair calls differ; preserved from Stage2.5.3 rules.
  - `UNKNOWN_CHAIN_PAIRING_AMBIGUOUS`: tied-best chain pairings yield differing calls.
  - `UNKNOWN_MISSING_COORDINATES`: CIF/coordinates missing.
  - `UNKNOWN_PARSE_FAILURE`: CIF parse failure.
  - `UNKNOWN_NO_POLYMER_CHAIN_SELF_MAP`: no chain self-mapped to full sequence.
  - `UNKNOWN_NO_TARGET_LIGAND_POSITION`: no viable target-CCD physical site.
  - `UNKNOWN_ALL_ZERO_OCCUPANCY`: all target ligand heavy atoms occupancy <=0.
  - `UNRESOLVED_DATA`: evaluation unresolved/insufficient data; reason preserved.

## 기존 증적 호환성

- 기존 31쌍(27/31 통과; 실패 P_02/P_03/N_10/N_15)과 기존 17쌍(13/17 통과; 실패 S_03/A_01/A_02/N_03) 및 96429536e·efa60c2cb 산출물은 수정하지 않는다. 새 패널은 `panel_id`로 분리해 소비한다.
- 모든 UNKNOWN/UNRESOLVED/실패는 분모에 포함하며 누락·삭제하지 않는다.
- W3 소비 시 join 누락은 fail-closed(비정상 종료)로 처리하고, 기존 실패·판정을 승인으로 재사용하지 않는다.
- 이 계약은 중앙 수용이나 외부 재현을 승인하지 않는다.
