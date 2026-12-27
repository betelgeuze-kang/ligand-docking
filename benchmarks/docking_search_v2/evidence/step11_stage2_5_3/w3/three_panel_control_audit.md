# Stage 2.5.3 W3 — 31-Pair Control Ledger and Central Approval Verifier

- status: `READY_FOR_CENTRAL_REVIEW`
- central acceptance: `SEPARATE_NOT_ASSUMED`
- official K preserved: `101`
- G4_STATUS: `BLOCKED`; G6_STATUS: `BLOCKED`; STAGE2_TRAINING_AUTHORIZED: `False`
- real approval issued: `False`
- actual control failures: `P_02, P_03, N_10, N_15` (4/31; 27/31 is technical only)

## Panel recomputation

| panel | commit | total | pass | fail | failures |
|---|---|---:|---:|---:|---|
| stage2_5_old13 | `81cc4916417178b130b46ca5f477165614ab0311` | 13 | 11 | 2 | P_02, P_03 |
| stage2_5_1_new9 | `7d2fb5d5c523ad05541b47c8eed2f1055a27a7da` | 9 | 8 | 1 | N_10 |
| stage2_5_2_fresh9 | `75adb14861358ccccf818e8a825c717755914220` | 9 | 8 | 1 | N_15 |

Combined old13+new9: 19/22 (failures P_02, P_03, N_10); all three panels: 27/31 (technical statistic only; failures P_02, P_03, N_10, N_15). Old 22 rows are never double-counted with fresh 9.

## Actual control failures

| pair | panel | expected | observed | cause |
|---|---|---|---|---|
| P_02 | stage2_5_old13 | SUPPORTED_DOMAIN_POCKET_OVERLAP | PARTIAL_DOMAIN_POCKET_OVERLAP | domain supported but overlap 0.265873 < 0.5 (>= 0.2 -> PARTIAL) |
| P_03 | stage2_5_old13 | SUPPORTED_DOMAIN_POCKET_OVERLAP | INDETERMINATE_WEAK_DOMAIN_POCKET | overlap 0.885350 >= 0.5 but domain unsupported because CA RMSD 4.084668 > 4.0 A |
| N_10 | stage2_5_1_new9 | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | WEAK_DOMAIN_NO_POCKET_SUPPORT | CA RMSD 5.028837 > 4.0 A makes domain unsupported; overlap 0.0 -> WEAK_DOMAIN_NO_POCKET_SUPPORT |
| N_15 | stage2_5_2_fresh9 | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | SUPPORTED_DOMAIN_POCKET_OVERLAP | domain supported and overlap 0.514706 >= 0.5 -> SUPPORTED instead of registered DOMAIN_ALIGNED |

N_15 alternate-position overlap 0 is diagnostic only; it does not replace the observed SUPPORTED outcome or erase the registered DOMAIN_ALIGNED failure.

## Approval verifier

- real-data production gate: `BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL`
- blockers: actual control failures P_02, P_03, N_10, N_15; central approval absent
- booleans-only approval: rejected; missing fresh panel: fail-closed; ID swap/duplicate/denominator shrink/failure deletion/hash mismatch/mixed versions: fail-closed
- isolated synthetic positive fixture: `APPROVED_FOR_REVIEW_ONLY` (review-only, non-sealing); production rejects synthetic evidence
- no official central approval file was issued by this workstream

## Invariants preserved

- 293 roster, 219 reported -> 198 corrected, 51 reported -> 37 corrected, 21 wrongly included, 14 removed from PB-pass intersection (exact list preserved)
- crystallography pass 87; structural PoseBusters pass 82; 4HP7 excluded UNKNOWN
- selected-sequence-only cluster scenarios 197 -> 303 -> 228 -> 215 -> 212; corrected new-only 15; official K=101
- existing W3 2.5.1/2.5.2 entrypoints both return identical blocked approval state

## Panel hashes and central reproduction

- panel and evidence SHA-256 list: `benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w3/panel_hashes.json`
- reproduction commands:
  - `python3 benchmarks/docking_search_v2/step11_stage2_5_3_w3_audit.py`
  - `python3 benchmarks/docking_search_v2/step11_stage2_5_3_w3_audit.py --verify-only`
  - `python3 -m pytest -q tests/unit/test_step11_stage2_5_3_w3_audit.py tests/unit/test_step11_stage2_5_2_w3_audit.py tests/unit/test_step11_stage2_5_1_w3_audit.py`
  - `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_3_w3_audit.py tests/unit/test_step11_stage2_5_3_w3_audit.py`
  - `git -C /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2 show 81cc4916417178b130b46ca5f477165614ab0311:benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv | sha256sum`
  - `git -C /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2 show 7d2fb5d5c523ad05541b47c8eed2f1055a27a7da:benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv | sha256sum`
  - `git -C /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2 show 75adb14861358ccccf818e8a825c717755914220:benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv | sha256sum`
  - `git -C /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2 show 75adb14861358ccccf818e8a825c717755914220:benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/control_registry.tsv | sha256sum`
  - `git -C /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2 show 75adb14861358ccccf818e8a825c717755914220:benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/control_panel_denominators.json | sha256sum`
  - `git -C /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2 show 75adb14861358ccccf818e8a825c717755914220:benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/sha256_manifest.json | sha256sum`

- ledger TSV: `benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w3/control_recompute_ledger_31.tsv`
- ledger canonical SHA-256: `f9f2be1756e9574b56cbac85ffa4808d655ed53e0731fa64287851cbc1151f2e`
