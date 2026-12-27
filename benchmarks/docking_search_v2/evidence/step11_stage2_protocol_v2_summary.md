# Step 11 Stage 2.0.2 Integrated Summary — Adversarial Correction & Protocol v2 Sync

- **Status:** `DRAFT_PROPOSAL_SYNCED_STAGE2_0_2_PENDING_OWNER_POLICY_DECISION`
- **Base commit:** `c4e2d263c9d88db1d0509fb85e7424ba37f46f72` (`main`)
- **Branch:** `feat/step11-stage2-sealed-r5-protocol-v2`
- **Canonical Stage 2.0.2 Contract Digest (`protocol_sha256`):** `fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1`
- **Guards:** `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `STAGE2_TRAINING_AUTHORIZED = false`, `locked_v1_exists = false`, `vault_sealed = false`, all 5 `claim_flags = false`, zero docking/training/inference/RMSD/mmCIF downloads/GPU/Torch.
- **Historical v1 spec:** `docs/protocols/SEALED_R5_PREREGISTRATION.md` preserved 100% untouched (`sha256 6743f3d296c278595f142af58793e60c5a512bbcb63d0c1ca84dfc7e2f95b195`).

## Stage 2.0.2 review corrections

- **P1-04** Reject duplicate PDB IDs after trimming and case normalization. Validate sequence digests and check cluster conflicts across the batch. Retain input identifiers.
- **P1-05** Require complete ligand and sequence channels, source coverage and exact agreement between pooled sets and cohort unions. Only measured empty sets support zero counts.
- **P2-02** Classify Lock-1 counts against the validated contract. A caller cannot lower the 150 target or override the 100 minimum. Count classification never authorizes sealing.
- **P2-03** The historical 131/133 limits apply to fixed audited pools and selection rules. W1 projections depend on a shared entry pass rate, within-cluster correlation and independent cluster survival. They do not cap realized yield.

The following Stage 2.0.1 results retain their original W1 and W3 evidence. This patch changes validation and interpretation. No new cohorts were added.

## Stage 2.0.1 findings

| Finding | Resolution & Central Verification |
|---|---|
| **P0-01** 2026 mixed into 2025 | **FIXED:** `extract_release_year_strict()` separates true `2025` (**7,151 raw / 1,465 prefilter**) vs `2026` (**6,995 raw / 1,701 prefilter**, `53.73%`), frozen at `snapshot_max_initial_release_date = 2026-12-23T00:00:00Z`. Calendar windows strictly exclude 2026 (`no_2026_entries_in_calendar_windows = true`), independently verified against raw local caches. |
| **P1-01** `E[K]` correlation & tail probs | **FIXED:** Exact Beta-Binomial cluster survival + exact Poisson-Binomial DP convolution over `rho in {0.0, 0.25, 0.50, 0.75, 1.0}` with 95% PI & `P(K >= 100 / 120 / 150)`. Calendar `2021–2025` strict Span B median `E[K]` = **99.96** (`rho=0`, `P(>=100)=52.4%`) → **76.58** (`rho=0.5`, `P(>=100)=0.09%`) → **58.00** (`rho=1.0`). Snapshot `2021–2026` strict Span B median `E[K]` = **123.29** (`rho=0`, `P(>=150)=0.031%`) → **92.97** (`rho=0.5`, `P(>=100)=20.2%`) → **68.85** (`rho=1.0`). |
| **P1-02** Binding-chain contradiction bypass | **FIXED:** Pre-filter validation blocks duplicate `auth_asym_id`, intra-/cross-PDB `seq_sha256 -> cluster_id` conflict, and contact contradictions (`3.0 Å / 4 res / 0 atoms`) fail-closed as `UNKNOWN_BINDING_CHAIN_CLUSTER` while preserving raw clusters in `leakage_audit_cluster_ids`. Both review counterexamples verified fail-closed. |
| **P1-03** 3-state Lock-1 & doc consistency | **FIXED:** Explicit 3-state machine (`BLOCKED_HARD_MIN_NOT_MET` `<100` / `HARD_MIN_MET_TARGET_NOT_MET` `100–149` / `TARGET_MET_PENDING_OTHER_GATES` `>=150`), frozen `window_end_utc = 2026-12-23T00:00:00Z`, zero `"2022–2025"` contradictions, zero `TBD_SYNC` placeholders. |
| **P2-01** SAP validation & unconditional MDE | **FIXED:** Canonical nested SAP validation rejects `mde_target_power = 0.2` and `power_analysis_unit = "atom"` even with attacker-recomputed `protocol_sha256`. Added exact unconditional McNemar MDE (`M ~ Binomial(N, d)` at `d=0.25`: `N=100` **14.42%p**, `N=150` **11.78%p**, `N=180` **10.71%p**) + §7.4 Power Reality Disclosure (`+2–3%p` requires ~2,180–4,900 clusters). |
| **W3 P5b** Residual-leakage deep audit | **COMPLETED:** `P5b` (`3,413 / 4,269 = 79.95%`, 1,375 clusters, 1,270 scaffolds) verified 0 on exact PDB/SMILES/InChIKey/`ECFP4>=0.85`/high-domain `0.50/50`/unknown-role; remaining pooled channels quantified (`[0.70, 0.85)` 229, Murcko scaffold 942, broad `[0.30, 0.50)` domain 1,351, near-span 188; `P5B_ZERO_LEAKAGE_CERTIFIED = false`). |
