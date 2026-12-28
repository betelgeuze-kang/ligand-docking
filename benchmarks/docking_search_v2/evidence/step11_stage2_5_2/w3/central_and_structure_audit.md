# Stage 2.5.2 W3 — P0 Corrections (219→198, 51→37), Dual-W2 Gate and 293-Candidate Structure Audit

- **Status:** `BLOCKED_CENTRAL_APPROVAL_AND_CONTROLS_FAILED_WITH_STRUCTURAL_AUDIT` — W2 old controls failed 11/13 (P_02,P_03) and followup controls failed 8/9 (N_10); central approval absent; 293 structural/PB audit preserved with corrected 219->198 and 51->37 counts; no new eligibility/K applied.
- **Base protocol commit:** `e93e1b2a2`; prior W3 commit `531b2ee0edcad93f9cf29a9e057d80ce312881c6`
- **Protocol v2.2 SHA-256:** `2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3` (preserved)
- **Guard:** `locked_v1_exists=False`, `vault_sealed=false`, `STAGE2_TRAINING_AUTHORIZED=false`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`; all claim flags false
- **Central approval:** received `False`; new criterion application authorized `False`; worker issued approval `False`

## 1. P0 — Central-Approval Verifier Hardening

- W2 evidence source: `git:81cc4916417178b130b46ca5f477165614ab0311`; bundle SHA-256 `f136423baea8a7973c6ca49f313b9ad0656d6e83582034f7cce0b5f5b51e06c1`
- Recomputed W2 controls: **11/13**; panel gate `False`; failures `P_02,P_03`
- Recomputed W2 followup controls: **8/9**; failures `N_10`
- Dual W2 commits: old `81cc4916417178b130b46ca5f477165614ab0311` (11/13) and followup `7d2fb5d5c523ad05541b47c8eed2f1055a27a7da` (8/9) both recomputed from raw TSVs; hardened approval gate `BLOCKED_W2_CONTROLS_OR_BINDING`
- Recomputed W2 pockets: 431 hit instances / 97 cases; affected clusters 53, losing all 49, supported clusters 4
- Verifier rejects missing evidence, booleans-only receipts, hash/protocol/target-set/W2-bundle mismatches, tampered control/pocket rows, missing trusted central anchor, and replayed approval IDs/nonces.
- Blocked reason: central approval blocked: W2 controls did not pass
- Prior-clear correction: legacy reported 219 → corrected 198; 21 removed (14 structural/PB pass); legacy intersection 51 → corrected 37; 4HP7 remains separate UNKNOWN; crystallography pass 87, structural/PB pass 82, PB rejects 5
- Corrected Span B diagnostic scenarios (official K=101 unchanged): baseline_573_only=197 (new_only=0), all_early_293_added=303 (new_only=106), structural_pb_pass_early_added=228 (new_only=31), reported_clear_structural_pb_pass_added=215 (new_only=18), corrected_clear_structural_pb_pass_added=212 (new_only=15)

### W2 control failures

| Pair | Group | Expected call | Observed call | Gate |
|---|---|---|---|---:|
| P_02 | positive_homolog | SUPPORTED_DOMAIN_POCKET_OVERLAP | PARTIAL_DOMAIN_POCKET_OVERLAP | 0 |
| P_03 | positive_homolog | SUPPORTED_DOMAIN_POCKET_OVERLAP | INDETERMINATE_WEAK_DOMAIN_POCKET | 0 |

## 2. P1 — All-293 Official Public mmCIF Structure Audit

- Official source `RCSB PDB public HTTPS` (`https://files.rcsb.org/download/{pdb_id}.cif.gz`); requested **293**, present **293**, failed/missing **0**; cache `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w3/mmcif` (private, not committed)
- Frozen procedure: crystallography pass **87/293**; PoseBusters pass **82/293**; combined structural+PB pass **82/293**
- Final statuses: `{"PASS_STRUCTURAL_PB": 82, "REJECT_STRUCTURAL_PB": 211}`
- Crystallography reject reasons: `{"ccd_atom_inventory_mismatch": 1, "covalent_struct_conn": 10, "heavy_atom_count_struct": 2, "ligand_instance_not_one": 139, "occupancy_not_one": 54}`
- PoseBusters not-run/reject reasons: `{"crystallography_not_pass": 206, "pb_failed": 5}`
- **4HP7:** `UNKNOWN_NO_POLYMER_SEQUENCE`; in 293 roster `False`; not promoted; coordinate download attempted `False`

## 3. Preliminary Sequence Impact vs Actual Structural Validation

- Prior sequence-only preliminary cluster impact (kept separate): 573 baseline = **197**, 573+293 = **303** clusters
- Actual structural+PB validation: **82/293** pass; prior clear-198 structural+PB pass **37**
- Post-structural sequence-cluster sensitivity: `COMPUTED_DIAGNOSTIC_ONLY`; combined clusters `228` (diagnostic only; not official K)
- **Official primary K remains 101; final new eligible count is null; no new pocket criterion applied.**

## 4. R4.1 Readiness and Blockers

| Blocker | Status | Detail |
|---|---|---|
| CENTRAL_APPROVAL_AND_W2_CONTROLS_GATE | BLOCKED | W2 controls recomputed 11/13 with failures P_02 and P_03; pockets are internally verified but controls fail; no trusted central approval evidence+anchor exists; booleans-only, missing, mismatched, tampered and replayed approval inputs are rejected. |
| NEW_CANDIDATE_POCKET_VERIFICATION | BLOCKED_CONTROLS_FAILED | W2 pocket audit 97 cases / 431 hits recomputed: 7 supported cases, 53 unresolved, 53 affected primary clusters, 49 losing all members (88 cases); controls fail so pocket verification cannot authorize new criteria. |
| G4_TIER_A_BINDING_SITE_3D | PARTIAL_3D_SITE_UNVERIFIED_FOR_NEW_CRITERIA | All 293 public mmCIF attempted (293 present, 0 missing); frozen crystallography/PB pass=82/293; new candidate pocket criterion is not approved, and the prior 116/123 candidate contact sets remain PARTIAL_3D_SITE_UNVERIFIED. |
| G4_INDEPENDENT_EVAL_N | BLOCKED | independent_eval N max 4 < 200 required; Stage 1.4 CCBy projection remains short. |
| G6_LOCK1_AND_VAULT | BLOCKED | Lock-1 K=101 < target 150; locked_v1 absent; vault_sealed=false; STAGE2_TRAINING_AUTHORIZED=false. |
| STAGE2_TRAINING_AND_SEALING | BLOCKED | No sealing, training, inference, docking or model execution was performed or authorized by this worker; all claim flags remain false. |

## 5. Limitations and Non-Sealing Statement

- W2 old controls failed 11/13 (P_02, P_03) and followup controls failed 8/9 (N_10); both pinned commits were independently recomputed and no central approval was issued or verified; new criteria remain blocked.
- Prior clear corrected from 219 to 198 (21 removed, 14 structural/PB-pass) and intersection 51->37; 4HP7 remains outside the 293 denominator; 87 crystallography / 82 structural+PB pass / 5 PB rejects are preserved.
- All 293 early candidates are retained in the structural audit denominator, including coordinate download failures and PoseBusters/crystallography rejects.
- 4HP7 remains a separate UNKNOWN_NO_POLYMER_SEQUENCE row outside the definable 293 and was not promoted.
- Prior 197->303 is a sequence-only preliminary cluster impact; post-structural cluster sensitivity is diagnostic and is not an official K.
- No new pocket criterion or official K=101 replacement was applied; all claim flags remain false.
- Frozen PoseBusters/crystallography checks establish technical crystal self-check status only; they cannot establish independent pose or affinity performance.
- Structural audit outcomes require central review before any R4.1 entry decision; the worker did not issue approval.

No real central approval was issued. No sealing, training, inference, docking, GPU or model execution was performed. All evidence is non-sealing and requires independent central review.
