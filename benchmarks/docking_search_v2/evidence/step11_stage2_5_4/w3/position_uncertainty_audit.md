# Stage 2.5.4 W3 — Stored-Evidence Hardening and Position Uncertainty Linkage

- status: `READY_FOR_CENTRAL_REVIEW`
- central acceptance: `SEPARATE_NOT_ASSUMED`
- official K preserved: `101`
- G4_STATUS: `BLOCKED`; G6_STATUS: `BLOCKED`; STAGE2_TRAINING_AUTHORIZED: `False`
- real approval issued: `False`; central acceptance is separate and not assumed

## P0-01 — stored evidence recomputation

The Stage 2.5.3 `--verify-only` path now reloads the pinned W2 commits from git, recomputes all 31 control rows and compares every JSON/TSV/panel hash/approval field exactly; tampering fails closed with exit code 1 and an explicit `AuditError`.

## P1-02 — W2 multi-position linkage

- pinned W2 commit: `96429536e5e8872785c7482566414d287478a433`
- pinned preregistration commit: `03d9013ba6d399c42338f5918940ea13bd3e63bc`
- 31 pairs / 181 inventory positions / 75 candidate calls (73 primary + 2 role alternative)
- site rule status counts: `{'NO_TARGET_LIGAND_NA': 6, 'OK_MULTI_POSITION_STABLE': 7, 'OK_UNIQUE_POSITION': 15, 'UNKNOWN_AMBIGUOUS_LIGAND_POSITION': 3}`
- multi-position 10 pairs: stable 7 = `N_07, N_10, N_12, N_16, P_01, P_02, P_13`; ambiguous 3 = `N_15, P_09, P_15`
- decision_change true 4: `N_15, P_02, P_09, P_15`
- preserved failures: `P_02, P_03, N_10, N_15`; 27/31 is technical reporting only.

### N_15 alternate-position check

- 2BXM IMN residue 2001: overlap `0.514706` (raw `0.5147058823529411`), call `SUPPORTED_DOMAIN_POCKET_OVERLAP`; residue 2002: overlap `0.000000` (raw `0.0`), call `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`; both contacts `16/15`, CA RMSD `0.289000`, 582 resolved CA pairs.
- The frozen failure (`gate_pass=false`) is preserved; the alternate 0 overlap is diagnostic only and does not replace the registered primary judgment.

### P_02 role separation

- Primary NAP residue 164: `PARTIAL_DOMAIN_POCKET_OVERLAP`, overlap `0.265873`, frozen gate `false`.
- Role-alternative FOL residue 161: `SUPPORTED_DOMAIN_POCKET_OVERLAP`, overlap `0.872928`, marked `role_alternative_sensitivity_only` and never a target ligand; it does not overwrite the official NAP decision.

## Counterexample ledger

- `19` mutation cases were blocked (`blocked=true`); details are in `counterexample_ledger.tsv`.
- CLI `--verify-only` exit codes: clean evidence `0`; tampered evidence `1` with `AuditError` on stderr (covered by tests).

## Evidence files

- `position_uncertainty_audit.json`
- `position_uncertainty_audit.md`
- `position_link_table.tsv` (31 rows)
- `counterexample_ledger.tsv`
- `sha256_manifest.json`

## Reproduction commands

- `python3 -B benchmarks/docking_search_v2/step11_stage2_5_4_w3_audit.py --build`
- `python3 -B benchmarks/docking_search_v2/step11_stage2_5_4_w3_audit.py --verify-only --output-dir benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w3`
- `python3 -B benchmarks/docking_search_v2/step11_stage2_5_3_w3_audit.py --verify-only --output-dir benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w3`
- `python3 -m pytest -q tests/unit/test_step11_stage2_5_4_w3_audit.py tests/unit/test_step11_stage2_5_3_w3_audit.py`
- `git -C /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2 show 96429536e5e8872785c7482566414d287478a433:benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w2/control_link_table.tsv | sha256sum`

This is a pre-review, non-sealing, post-hoc exploratory audit of frozen controls; it is not independent experimental validation or central approval.
