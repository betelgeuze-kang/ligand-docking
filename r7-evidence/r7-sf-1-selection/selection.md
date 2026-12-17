# R7-SF-1 candidate selection record

- contract: `r7-sf1-selection/1.0.0`
- rule_id: `r7-sf1-preregistered-primary-candidate-id-v1`
- population: `r7-evidence/r7-1a3b-rev7/selection/eligibility.rows.tsv`
- population_sha256: `21cde3350d29b6dff4b69cf6a27a2b45fb7fd6560d0d0242dda7e1b5947e9a18`
- field_map: `{"target_id": "target", "candidate_id": "file", "role": "role"}`
- eligible_targets: `['1gpk', '3b27']`
- selected_target: `1gpk`
- candidate_ids: `['1gpk_159', '1gpk_182', '1gpk_194', '1gpk_231']`
- candidate_set_sha256: `948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489`
- selection_sha256: `cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd`

selection_sha256 covers selection.json (indent=1, sort_keys=True, trailing newline)
with the selection_sha256 key removed; file sha256 is reported in the bundle manifest.

Selection uses only frozen eligibility and bytewise ids; no RMSD/score input.
