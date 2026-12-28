# Stage 2.5.7 W1 — Task ④ Stash Third-Parent Lineage and Numeric-Invariance Audit

- Generated: `2026-12-28T04:22:58Z`
- Branch: `codex/step11-s25-w1-g4`; task start HEAD: `e13237da390345bd036bb4d7e83cf05d351318ce`; HEAD at generation: `e13237da390345bd036bb4d7e83cf05d351318ce`
- `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `R4_1_STATUS = BLOCKED`, official `K=101`, official Ki `2/200`, Kd `0/200`
- Non-sealing, zero-torch, zero-network (read-only local git object reads only); frozen evidence and stash untouched.

## Executive summary

- Stash commit `e86c096d52bd83b1657dd2fb576300141cadf82e` has third parent tree `e00940557bb3385e11579327c333acc19edaad7b` containing exactly **8** files.
- All **8** files were reconstructed into `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w1/isolated_stash_e86c096d5_third_parent` using `git show <tree>:<path>`; every SHA-256 and git blob OID matches the stash third-parent original.
- Original vs recovery commit `1c67def7310a3dfc91204b12bac861970dec8e09`: **4 unchanged**, **4 changed**.
- Current working tree matches recovery for **8/8** files.
- All **11** line/leaf differences are classified as timestamp metadata, derived SHA-256 metadata, dead-store removal, or redundant f-string-prefix removal; unclassified changes = 0.
- Numeric mutations detected: **0**; all numeric-invariance checks passed: `True`.
- **`initial_recovery_observation_state = UNKNOWN`** — the files observed at the instant of initial recovery cannot be certified.
- Stash was not modified, and no new collection, docking, inference, training, GPU, or network work was performed.

## Stash / commit provenance

- Stash commit: `e86c096d52bd83b1657dd2fb576300141cadf82e` (e86c096d5); message: `On step11-s25-w1-g4: WIP stage2.5.5 W1 audit`
- Parents: `ee449428fbcf4f75d89bf061da1951b8974c50d2`, `10acc064e48c567ad2f6633d0377c0bd21afa41b`, `2f9b3a44048d8486fa110e889039a8cde1123551`; third-parent tree: `e00940557bb3385e11579327c333acc19edaad7b`
- `refs/stash`: `e86c096d52bd83b1657dd2fb576300141cadf82e` (matches stash commit: `True`)
- Recovery commit: `1c67def7310a3dfc91204b12bac861970dec8e09`

## Original / recovery / current hash table

| repo-relative path | original blob | recovery blob | original SHA-256 | recovery/current SHA-256 | changed |
|---|---|---|---|---|---|
| `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_additional_access_attempts.csv` | `67caacc2dbee` | `67caacc2dbee` | `0b93910ff8e8a491` | `0b93910ff8e8a491` | `False` |
| `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_denominator_ledger.csv` | `56636d578228` | `56636d578228` | `f591bd98df557586` | `f591bd98df557586` | `False` |
| `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_source_strategy.csv` | `e28425ca1708` | `e28425ca1708` | `f16a4aa60c03d1ea` | `f16a4aa60c03d1ea` | `False` |
| `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_two_row_evidence.csv` | `b6dd05350a56` | `b6dd05350a56` | `ba0c434768bf45d3` | `ba0c434768bf45d3` | `False` |
| `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_contract_change_proposal.md` | `615426ed7610` | `375c78150c92` | `7b597f31ef153ca8` | `ae6b1bf502b9b944` | `True` |
| `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_p0_p1_followup_audit.json` | `0eaa2f9a8f7d` | `9b9d8e78a925` | `a94a61dda192ba69` | `52c4e66b90a24c39` | `True` |
| `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_p0_p1_followup_audit.md` | `3350cabee018` | `7f9f728f4eae` | `b9db7cf7cab34980` | `e40552c4932e3629` | `True` |
| `benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py` | `b8a4a09c17ad` | `ee61e1bc28c0` | `0f4d3703eba9a6c4` | `7c83e3718c925a7c` | `True` |

Full 40-hex blob OIDs, full SHA-256 digests, byte counts, isolated paths and current-file hashes are in `stash_third_parent_original_recovery_current_hash_table.csv` and the JSON evidence.

## Semantic diff (stash third parent → recovery commit)

| id | file | locator | classification | original | recovery |
|---|---|---|---|---|---|
| D001 | `step11_stage2_5_5_w1_contract_change_proposal.md` | `line:3->3` | `TIMESTAMP_METADATA` | <code>- Generated: &#96;2026-12-28T00:20:25Z&#96;</code> | <code>- Generated: &#96;2026-12-28T01:59:57Z&#96;</code> |
| D002 | `step11_stage2_5_5_w1_p0_p1_followup_audit.json` | `$.generated_at_utc` | `TIMESTAMP_METADATA` | <code>2026-12-28T00:20:25Z</code> | <code>2026-12-28T01:59:57Z</code> |
| D003 | `step11_stage2_5_5_w1_p0_p1_followup_audit.json` | `$.output_files.contract_proposal_md.sha256` | `DERIVED_SHA256_METADATA` | <code>7b597f31ef153ca870f59a643339abcbca3c6c71d6bd4ad1a78c7770919bc02e</code> | <code>ae6b1bf502b9b944257e7551ad6deec9f6fe4abb3efad3f5e9c955ab4e4a658e</code> |
| D004 | `step11_stage2_5_5_w1_p0_p1_followup_audit.json` | `$.output_files.md.sha256` | `DERIVED_SHA256_METADATA` | <code>b9db7cf7cab34980ac493642163ce0794d8ecf7fd449a7541c10b4773561d173</code> | <code>e40552c4932e3629d487ccb7d708cf3462f205a7b566371f62f3cbe4f79b77a0</code> |
| D005 | `step11_stage2_5_5_w1_p0_p1_followup_audit.json` | `$.p1_contract_change_proposal.sha256` | `DERIVED_SHA256_METADATA` | <code>7b597f31ef153ca870f59a643339abcbca3c6c71d6bd4ad1a78c7770919bc02e</code> | <code>ae6b1bf502b9b944257e7551ad6deec9f6fe4abb3efad3f5e9c955ab4e4a658e</code> |
| D006 | `step11_stage2_5_5_w1_p0_p1_followup_audit.json` | `$.script_sha256` | `DERIVED_SHA256_METADATA` | <code>0f4d3703eba9a6c4752b5512010a7b4e77a5c643126222e2dba78a809d1e26e8</code> | <code>7c83e3718c925a7cc1c0da01800b3f732550345a1f143df65a9dad76a6d18632</code> |
| D007 | `step11_stage2_5_5_w1_p0_p1_followup_audit.json` | `$.source_hash_checks.script_sha256` | `DERIVED_SHA256_METADATA` | <code>0f4d3703eba9a6c4752b5512010a7b4e77a5c643126222e2dba78a809d1e26e8</code> | <code>7c83e3718c925a7cc1c0da01800b3f732550345a1f143df65a9dad76a6d18632</code> |
| D008 | `step11_stage2_5_5_w1_p0_p1_followup_audit.md` | `line:3->3` | `TIMESTAMP_METADATA` | <code>- Generated: &#96;2026-12-28T00:20:25Z&#96;</code> | <code>- Generated: &#96;2026-12-28T01:59:57Z&#96;</code> |
| D009 | `step11_stage2_5_5_w1_p0_p1_followup_audit.md` | `line:232->232` | `DERIVED_SHA256_METADATA` | <code>  "script_sha256": "0f4d3703eba9a6c4752b5512010a7b4e77a5c643126222e2dba78a809d1e26e8",</code> | <code>  "script_sha256": "7c83e3718c925a7cc1c0da01800b3f732550345a1f143df65a9dad76a6d18632",</code> |
| D010 | `step11_stage2_5_5_w1_p0_p1_followup_audit.py` | `delete_line:1063` | `DEAD_STORE_ASSIGNMENT_REMOVAL` | <code>    gate_1 = chembl_1["g4_gate_result"]</code> | <code></code> |
| D011 | `step11_stage2_5_5_w1_p0_p1_followup_audit.py` | `line:1756->1755` | `REDUNDANT_FSTRING_PREFIX_REMOVAL` | <code>        f"- Frozen invariants: &#96;K=101&#96;, official Ki &#96;2/200&#96;, Kd &#96;0/200&#96;, &#96;locked_v1&#96; absent, &#96;vault_sealed=False&#96;, &#96;STAGE2_TRAINING_AUTHORIZED=False&#96;",</code> | <code>        "- Frozen invariants: &#96;K=101&#96;, official Ki &#96;2/200&#96;, Kd &#96;0/200&#96;, &#96;locked_v1&#96; absent, &#96;vault_sealed=False&#96;, &#96;STAGE2_TRAINING_AUTHORIZED=False&#96;",</code> |

## Numeric-invariance checks

- `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_additional_access_attempts.csv`: byte-identical; numeric mutations = 0.
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_denominator_ledger.csv`: byte-identical; numeric mutations = 0.
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_source_strategy.csv`: byte-identical; numeric mutations = 0.
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_two_row_evidence.csv`: byte-identical; numeric mutations = 0.
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_contract_change_proposal.md`: classifications=['TIMESTAMP_METADATA'], numeric mutations=0, checks=`{"metadata_normalized_text_equal": true, "numeric_mutations": 0}`.
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_p0_p1_followup_audit.json`: classifications=['DERIVED_SHA256_METADATA', 'TIMESTAMP_METADATA'], numeric mutations=0, checks=`{"json_changed_leaf_count": 6, "json_numeric_leaf_count": 247, "json_numeric_leaves_equal": true, "numeric_mutations": 0}`.
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_p0_p1_followup_audit.md`: classifications=['DERIVED_SHA256_METADATA', 'TIMESTAMP_METADATA'], numeric mutations=0, checks=`{"metadata_normalized_text_equal": true, "numeric_mutations": 0}`.
- `benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py`: classifications=['DEAD_STORE_ASSIGNMENT_REMOVAL', 'REDUNDANT_FSTRING_PREFIX_REMOVAL'], numeric mutations=0, checks=`{"comments_equal": true, "normalized_ast_equal": true, "numeric_literal_count": 193, "numeric_literals_equal": true, "numeric_mutations": 0}`.

## Limitations

- `initial_recovery_observation_state = UNKNOWN`: only git object bytes and current working-tree bytes are certified; the observation state at initial recovery time is not recoverable from these artifacts.
- The semantic classification covers every textual difference between the stash third parent and recovery commit for the eight files; four CSV files are byte-identical and four text files contain only the 11 classified changes.
- This audit is read-only with respect to the stash and frozen evidence; no new data acquisition or scientific evaluation was performed.
