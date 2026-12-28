# Stage 2.5.2 W3 · prior_clear correction, Span B scenarios, dual-W2 & approval binding

- status: `READY_FOR_CENTRAL_REVIEW` (central acceptance: `SEPARATE_NOT_ASSUMED`)
- protocol: `step11_stage2_4_statistical_protocol_v2_2.json` v2.2 frozen, SHA-256 `2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3`
- official K: `101` preserved; new criterion applied: `false`; sealing/training/inference/docking: all forbidden

## P0 prior_clear 51→37 correction

| item | count |
|---|---:|
| roster denominator (preserved) | 293 |
| reported prior_clear_198 (buggy, omitted diagnostic_short_hold) | 219 |
| corrected prior_clear_198 | 198 |
| wrongly included | 21 |
| wrongly included & structural/PB pass | 14 |
| reported clear & structural/PB pass (51) | 51 |
| corrected clear & structural/PB pass (37) | 37 |
| crystallography pass / reject | 87 / 206 |
| structural/PB pass / PB reject among crystallography pass | 82 / 5 |

Removed 14 among the 51: `3AJK, 3U05, 3U08, 3U0U, 4AGZ, 4AH0, 4AH1, 4BE2, 4FXM, 4IJ0, 4ITD, 4NCW, 4O5W, 4O5X`

## P0 selected-structure-only Span B scenarios

| scenario | structures | early added | clusters | new-only clusters | new-only early members |
|---|---:|---:|---:|---:|---:|
| baseline_573_only | 573 | 0 | 197 | 0 | 0 |
| all_early_293_added | 866 | 293 | 303 | 106 | 211 |
| structural_pb_pass_early_added | 655 | 82 | 228 | 31 | 38 |
| reported_clear_structural_pb_pass_added | 624 | 51 | 215 | 18 | 21 |
| corrected_clear_structural_pb_pass_added | 610 | 37 | 212 | 15 | 18 |

- Qualification: fident >= 0.30 and min(aligned-span coverage of query/target) >= 0.80; induced graph uses selected structures' sequences only.
- qualified directed rows: 768, unique edges: 768.
- Baseline 197 / all early 303 / structural-PB 228 / reported-clear-PB 215 / corrected-clear-PB 212 reproduced; corrected new-only clusters = 15.
- Official K=101 is unchanged; these are separate sensitivity counts, not an official criterion change.

## P0 dual-W2 verification & approval gate

- old W2 commit `81cc4916417178b130b46ca5f477165614ab0311`: schema A, controls `11/13` (fail: `P_02, P_03`), panel_gate_pass=`False`
- follow-up W2 commit `7d2fb5d5c523ad05541b47c8eed2f1055a27a7da`: schema B, new controls `8/9` (fail: `N_10`), panel_gate_pass=`False`
- pocket integrity verified: `True` (cases=97, hits=431, clusters=53, affected=53, losing_all=49)
- real approval supplied: none; gate status `BLOCKED_W2_CONTROLS_OR_BINDING`; approved=`false`
- blockers: `OLD_W2_CONTROLS_FAILED_11_OF_13_P_02_P_03, FOLLOWUP_W2_CONTROLS_FAILED_8_OF_9_N_10`
- six booleans only: `INSUFFICIENT_AND_IGNORED`
- synthetic positive path (isolated test-only fixture): `APPROVED_FOR_REVIEW_ONLY`; production without opt-in: `BLOCKED_APPROVAL_VERIFICATION_FAILED`
- old hit calls: `{'DOMAIN_ALIGNED_NO_POCKET_OVERLAP': 38, 'INDETERMINATE_WEAK_DOMAIN_POCKET': 2, 'NONCONTACT_CANDIDATE_CHAIN': 1, 'PARTIAL_DOMAIN_POCKET_OVERLAP': 9, 'SUPPORTED_DOMAIN_POCKET_OVERLAP': 16, 'UNRESOLVED_DATA': 210, 'WEAK_DOMAIN_NO_POCKET_SUPPORT': 155}`
- old case calls: `{'EVALUATED_NO_SUPPORTED_OVERLAP': 32, 'INDETERMINATE_OVERLAP': 5, 'SUPPORTED_OVERLAP': 7, 'UNRESOLVED': 53}`

## Non-sealing & R4.1 readiness

- G4: `BLOCKED`; G6: `BLOCKED`; STAGE2_TRAINING_AUTHORIZED: `False`; vault_sealed: `False`; locked_v1_exists: `False`
- No sealing, training, inference, docking, public data upload, merge, push, or other worker call was performed.
- Missing/malformed/tampered inputs and missing approval bindings fail closed; original evidence/caches/denominators preserved.

## Summary verdict

`READY_FOR_CENTRAL_REVIEW` — W3 correction and fail-closed evidence are complete for central review; central acceptance is separate and no R4.1/G4/G6 unlock is granted.
