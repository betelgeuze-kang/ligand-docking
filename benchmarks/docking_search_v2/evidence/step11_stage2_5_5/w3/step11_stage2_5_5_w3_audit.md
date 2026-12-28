# Stage 2.5.5 W3 — Independent 17-Pair Recomputation & Four-Panel 48-Pair Approval Integration

- Worktree: `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w3`
- Branch: `codex/step11-s25-w3-early`
- Base commit: `f6d59002c2dc6b341de481e95820c6363e48feab`
- W2 locked pre-registration commit: `596293125b88d5c46addaefa9190f5da27f7fdc7`
- W2 locked submission commit: `efa60c2cb9629246a4b1e3166315144e0d83d77e`
- Status: `BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL`
- Central approval received: `false`
- Ready for central review: `true`
- Production approval gate: `approved=false`, `new_criterion_application_authorized=false`
- Four-panel ledger: 48 pairs (40 pass / 8 fail)
- Old 31: 31 pairs / failures: N_10, N_15, P_02, P_03
- New 17: 17 pairs / failures: A_01, A_02, N_03, S_03
- New 17 raw position recomputation: 96 positions, 89 selected
- Official K=101 invariant and 293/198/82/37/4HP7 UNKNOWN preserved: `true`
- Central review response positions/selected: `96` / `89`; exact prior-sequence matches: `1AXW, 1GSY, 1I0X`; exploratory sensitivity: `9/13`
- P_05 ambiguity: UNKNOWN preserved; 13/17 is gate pass count, not expected-label accuracy (12/17 expected-label matches).
- Old 31 approval status and new 17 actual priority are reported separately; ambiguity controls present 0/2.

## Panel Breakdown

| Panel | Total | Pass | Fail | Failure IDs |
|---|---:|---:|---:|---|
| `stage2_5_old13` | 13 | 11 | 2 | P_02, P_03 |
| `stage2_5_1_new9` | 9 | 8 | 1 | N_10 |
| `stage2_5_2_fresh9` | 9 | 8 | 1 | N_15 |
| `stage2_5_4_w2_independent_multiposition_v1` | 17 | 13 | 4 | A_01, A_02, N_03, S_03 |

## Source / Contract Pins

- W2 pre-registration commit: `596293125b88d5c46addaefa9190f5da27f7fdc7`
- W2 submission commit: `efa60c2cb9629246a4b1e3166315144e0d83d77e`
- W2 pre-registration JSON sha256: `ca1eb9d9f43adf6c1a50a8971eb9d56ac8903fe3f9ee3de7de10bc3c09c3edf2`
- W2 protocol sha256: `2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3`
- Unified protocol version: `stage2_5_5.W3.review_only_non_sealing`
- Unified protocol sha256: `65f943efc75e9cea34d5503f051f779e83dea25bba8f75fee4b49444973691bc`
- Target set sha256: `8e7535339912499015823bca307ec9e4184ca56b49c760e33f374e2472cf1d12`
- Unified 48 ledger canonical sha256: `d8fa63a341693882d805f7508336f523258046c30c535be86b6b702fe3dc7159`
- Position ledger canonical sha256: `49d26702b69a6b4b77e69ac15a135c2c9a31ad3af1691b6e6c0e0acdb24bf2a4`
- Manifest sha256: `e8587a0e0b9020608e6f1fcbbb4f46a0f7ad59ee866579eed067984502a88c7f`

## Independent Checks & P0-01–P0-06 Counterexample Ledger

| Case | Risk | Independent Check | Result |
|---|---|---|---|
| P0-01 | duplicate/missing/zero pair IDs and key sharing | composite (panel_id,pair_id) uniqueness, roster key equality, panel row counts | `BLOCKED_FAIL_CLOSED` |
| P0-02 | failure deletion or flip control pass by selecting passing rows | all 48 rows recomputed; failure set pinned 8; panel counts pinned 13/9/9/17 | `BLOCKED_FAIL_CLOSED` |
| P0-03 | cross-panel data mixing or swapped panel/pair metadata | canonical roster metadata per composite key + source commits/hashes binding | `BLOCKED_FAIL_CLOSED` |
| P0-04 | old/new version mixing or missing new-position table | panel kind + source commits + 17-pair new panel/protocol hash binding | `BLOCKED_FAIL_CLOSED` |
| P0-05 | boolean-only approval, scope violation or nonce replay | strict fields + canonical body hash + non-sealing false scope + single-use nonce ledger | `BLOCKED_FAIL_CLOSED` |
| P0-06 | production/synthetic mixing or manifest/tamper modification | isolated SYNTHETIC_ marker + production rejects synthetic + manifest/SHA checks | `BLOCKED_FAIL_CLOSED` |

## Isolated Synthetic Positive Fixture

- Isolated from production ledger: `true`
- Production dataset contains synthetic rows: `false`
- Synthetic positive gate: `APPROVED_FOR_REVIEW_ONLY` (approved=`true`, review-only=`true`, sealing allowed=`false`)
- Synthetic replay gate: `BLOCKED_APPROVAL_VERIFICATION_FAILED`
- Synthetic in production: `BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION`
- Synthetic fixture sha256: `10ae531dffa9ee0c0e60d18d03e1ecfa20499bfa80c07c7dbe24d8767b6e2cfb`

## Non-Sealing Guards

- G4_STATUS: `BLOCKED`
- G6_STATUS: `BLOCKED`
- STAGE2_TRAINING_AUTHORIZED: `False`
- vault_sealed: `False`
- official K: `101`
- new_criterion_application_authorized: `False`

## Local Detail Records

- `unified_48_pair_ledger_tsv`: `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w3/unified_48_pair_ledger.tsv` (size=40483, sha256=`b4166fcb1c24409e41b1800aaf98424913cc7aa4dff09601ed99359712e0d631`)
- `new17_position_ledger_tsv`: `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w3/new17_position_ledger.tsv` (size=58572, sha256=`2b8b5806e1a355c440d12c8fac4a24e39e49fa450afc7ed5fc66ba026817b809`)
- `counterexample_ledger_tsv`: `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w3/counterexample_ledger.tsv` (size=1253, sha256=`2bb2e3903793f131bde276e225d53fdcae80699e4dbcef616013533fa58c9fc8`)
- `raw_recomputation_provenance_json`: `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w3/raw_recomputation_provenance.json` (size=9127, sha256=`6cf30668dce6dd5871d3c8f39606e4f06e33348fbe60597bfcc323a9819249a0`)
- `isolated_synthetic_positive_fixture_json`: `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w3/synthetic_positive_fixture_48.json` (size=106139, sha256=`10ae531dffa9ee0c0e60d18d03e1ecfa20499bfa80c07c7dbe24d8767b6e2cfb`)

Production approval remains BLOCKED because actual old/new control failures exist and no central approval bundle has been received. Synthetic positive data is isolated test evidence only and never enters the production ledger.
