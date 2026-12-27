# Stage 2.5 W3 — 2010–2014 Early Candidate Independent Preflight

- **Status:** `READY_FOR_CENTRAL_REVIEW` — `INDEPENDENT_PREFLIGHT_NOT_ELIGIBILITY`
- **Base:** `e93e1b2a2`; branch `codex/step11-s25-w3-early`
- **Protocol:** v2.2 `2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3`
- **Guard:** `locked_v1_exists=False`, `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`
- **New criterion authorization:** `False`; W2 gate status `BLOCKED_MISSING_W2_CONTROLS_AND_POCKET_VERIFICATION`
- **Non-sealing:** all claim flags false; zero network, docking, training, GPU; no new mmCIF downloads or PoseBusters runs.

## 1. Frozen Cohort Accounting

- Definable roster: **293** candidates; by year: 2014=83, 2013=79, 2012=47, 2011=47, 2010=37
- Roster SHA-256: `5336777060977cbfda4b734f27ba25cfec97fa0d0f08174b1842df88cbbc7cfd`
- Disjoint from baseline 1801: `True`; disjoint from 573 PB-pass set: `True`
- Unique sequences: 213 (occurrences 329)
- 4HP7 UNKNOWN verification: `UNKNOWN_NO_POLYMER_SEQUENCE`, denominator preserved `True`, included in 293 `False`

## 2. Exposure, Duplicates and Provisional Sequence Checks

- Historical PDB exposure overlaps among 293: **0** (diagnostic, not final).

| Source | Source size | Overlap with 293 |
|---|---:|---:|
| baseline_1801 | 1801 | 0 |
| baseline_573_pb_pass | 573 | 0 |
| eval_canonical | 815 | 0 |
| historical_rmsd_605 | 605 | 0 |
| locked_v1 | 0 | 0 |
| prior_cohorts | 21548 | 0 |
| prior_g4_strict | 21548 | 0 |
| training_manifest | 4269 | 0 |

- Sequence unique count: 213; exact strict-reference duplicate hashes: 0
- Global pairwise pairs evaluated: 1017075; v2.2 pair hits: 117; legacy pair hits: 26521
- Local search rows: default 4568, short-mode 521
- Diagnostic sequence-excluded: **56**; short-hold: **25**; sequence-clear diagnostic: **214** (non-final).
- Short-reference exact matches (15–49): short_reference_exact_match_15_49=0, short_reference_micro_fragment_lt_15=31; short reference meta {'short_ref_count_15_49': 37, 'micro_ref_count_lt15': 84}

## 3. Ligand and LIT-PCBA Channels (Diagnostic)

- Ligand diagnostic excluded count: **28**; duplicate candidate ligand groups: 36
- LIT-PCBA rows scanned: 1565523 / declared 1565523; invalid rows 0; bad queries 24
- LIT hit candidates: 28

## 4. Coordinate / Pocket Channel — UNKNOWN

- `UNKNOWN_COORDINATES_NOT_CACHED`: local coordinate files found for **0 / 293**; missing **293**; downloads 0; PoseBusters runs 0
- Baseline cache files: 1801 (expected 1801); binding-site 3D verification `UNKNOWN_NO_COORDINATES_PENDING_W2`

## 5. Preliminary Cluster Impact vs Existing 573 (Not Final K)

- `PRELIMINARY_SEQUENCE_GRAPH_ONLY_NOT_ELIGIBILITY` over `frozen 573 PoseBusters-pass structures + 293 definable early candidates`
- Baseline 573 structure clusters: **197**; combined 573+293: **303**; net delta: **106**
- Early-only clusters: 106; baseline clusters absorbing early: 24; early joined baseline: 82; early new-only: 211
- Caveat: This is a provisional sequence-similarity cluster-impact estimate only. It does not use new-candidate binding-chain attribution, structural PoseBusters, coordinates, pockets/controls, or official v2.2 eligibility and must not be reported as a new frozen K or cluster count.

## 6. W2 Controls/Pockets Gate and R4.1 Readiness

- W2 gate: `BLOCKED_MISSING_W2_CONTROLS_AND_POCKET_VERIFICATION` — W2 control/pocket verification receipt is absent; any new candidate criterion application or final eligibility is blocked until W2 completion and central approval.
- R4.1 entry ready: **False**; G4 `BLOCKED`, G6 `BLOCKED`, training authorized `False`

| Blocker | Status | Detail |
|---|---|---|
| LOCK1_NOT_FROZEN_OR_SEALED | BLOCKED | locked_v1_absent=true, vault_sealed=false, Lock-1 current K=101; target 150 not met (hard minimum 100); sealing requires PoseBusters 100% gate, zero-leakage-all-channels gate, provenance/manifest gate and owner approval. |
| G4_TIER_A_STRICT_BLOCKED | BLOCKED | G4_STATUS=BLOCKED; binding-site 3D status PARTIAL_3D_SITE_UNVERIFIED (prior 3D refs missing; 116/123 candidate contact sets), independent evaluation N max 4 < 200 (Kd 1 / Ki 4), no threshold weakening or surrogate fallback. |
| G6_SEALED_R5_LOCK1_BLOCKED | BLOCKED | G6_STATUS=BLOCKED; locked_v1 absent and vault unsealed; independent evaluation separation and owner approval not established. |
| W2_CONTROLS_AND_POCKETS_NOT_APPROVED | BLOCKED | W2 control/pocket verification receipt is absent; any new candidate criterion application or final eligibility is blocked until W2 completion and central approval. |
| NEW_CANDIDATE_STRUCTURAL_AND_COORDINATE_CHANNELS_INCOMPLETE | BLOCKED_PENDING | New 293 early candidates have no local mmCIF coordinates (UNKNOWN_COORDINATES_NOT_CACHED); structural PoseBusters, binding-site/coordinate, pocket, and 3D leakage checks are UNKNOWN and not completed; 4HP7 remains UNKNOWN with no polymer sequence. |
| NEW_CANDIDATE_EXPOSURE_AND_DUPLICATE_REVIEW_PENDING | BLOCKED_PENDING | Diagnostic exposure check found 0 early candidates overlapping frozen historical sources; W2 control and central review are required before final interpretation. |
| R41_CROSS_LEAKAGE_GATE_NOT_EXECUTED | BLOCKED | Bidirectional Lock-1/final-clean-corpus cross-leakage gate (PDB exact, ligand exact/ECFP4, full-chain/local/site) is not executable before Lock-1 freeze, final corpus approval, and W2/central gates. |
| OWNER_APPROVAL_AND_TRAINING_AUTHORIZATION_MISSING | BLOCKED | STAGE2_TRAINING_AUTHORIZED=false; owner approval and explicit authorization for any R4.1 clean training or independent evaluation are absent. |
| INDEPENDENT_EVALUATION_SEPARATION_PENDING | BLOCKED | R4.1 requires separate independent-evaluation data not used for training or selection; this audit is retrospective development preflight and cannot establish independent pose performance. |

## 7. Limitations and Non-Sealing Statement

- Retrospective development preflight only; cannot demonstrate independent pose performance.
- New 293 candidates are not a new frozen eligibility cohort; all diagnostic flags are non-final.
- No local coordinates for early candidates: coordinate/binding-site/pocket/PoseBusters channels remain UNKNOWN.
- W2 control/pocket verification receipt and central approval are absent; no new criterion may be finalized.
- 4HP7 is UNKNOWN_NO_POLYMER_SEQUENCE and excluded from the definable 293 only; denominator and UNKNOWN accounting are preserved.
- Local and global searches are heuristic; absence of remote homology is not certified.
- Preliminary sequence graph over 573+293 is not the official v2.2 binding-chain attribution or K.

Committed JSON SHA is reported in the run receipt; evidence is non-sealing. `final_new_eligible_count=None`.
