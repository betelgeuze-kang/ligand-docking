# Step 11 Stage 2.0 Integrated Summary — Sealed-R5 Protocol v2 Design, Multi-Year Feasibility & P4 Corpus Pre-Audit

- **Status:** `DRAFT_PROPOSAL_SYNCED_PENDING_OWNER_POLICY_DECISION`
- **Base commit:** `c4e2d263c9d88db1d0509fb85e7424ba37f46f72` (`main`)
- **Branch:** `feat/step11-stage2-sealed-r5-protocol-v2`
- **Canonical Contract Digest (`protocol_sha256`):** `cf8b1e26d19da27231cbb002fec1ba19b564296cef9bc7a44822bd6b32431da7`
- **Guards:** `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `STAGE2_TRAINING_AUTHORIZED = false`, `locked_v1_exists = false`, `vault_sealed = false`, all 5 `claim_flags = false`, zero docking/training/inference/RMSD/mmCIF downloads/GPU/Torch.
- **Historical v1 spec:** `docs/protocols/SEALED_R5_PREREGISTRATION.md` preserved 100% untouched (`sha256 6743f3d296c278595f142af58793e60c5a512bbcb63d0c1ca84dfc7e2f95b195`).

## 1. W1 Multi-Year Feasibility (2021–2025, 0 mmCIF downloads)
- **Unaudited 327/366 post-2025 entries:** **0** novel independent clusters under governing `strict_current_g4_scope` Span B (**1** under `verified_g4_scope`).
- **Verdict:** `PROTOCOL_V2_NO_CUTOFF_THROUGH_2021_REACHES_150_SPAN_B_STRICT; 2021_CLEARS_100_HARD_MIN_WITH_20PCT_MARGIN_MEDIAN_ONLY`
- `2025_only`: strict Span B projected **52.8 / 58.3 / 62.6** (verified **61.6 / 67.8 / 71.3**)
- `2024_2025`: strict Span B projected **71.6 / 79.3 / 85.4** (verified **82.8 / 91.5 / 96.4**)
- `2023_2025`: strict Span B projected **86.8 / 96.3 / 103.8** (verified **101.3 / 112.2 / 118.2**)
- `2022_2025`: strict Span B projected **98.7 / 109.8 / 118.4** (verified **117.7 / 130.7 / 137.9**)
- `2021_2025`: strict Span B projected **110.9 / 123.3 / 132.9** (verified **132.7 / 147.3 / 155.4**)

## 2. W2 Protocol v2 Contract & Governance Engine
- Pure-stdlib, Zero-Torch, fail-closed validator (`step11_sealed_r5_protocol_v2_contract.py`) enforcing all v1 non-weakening invariants, P2-01 binding-chain-anchored `<= 5.0 Å` cluster attribution with union fail-closed leakage, single primary endpoint (`exact two-sided McNemar`, `alpha = 0.05`) + `m = 5` Holm-Bonferroni secondary family.
- Exact 80%-power McNemar MDE at discordance `d = 0.25`: `N=100` → **13.48%p**, `N=150` → **11.55%p**, `N=180` → **10.59%p**.

## 3. W3 P4 Residual-Leakage Audit & Preregistration Spec
- **15 unknown-chain-role RR7 pairs:** 17 unclassified structures (16 train + `1a30` eval), all `no_true_ligand_ccd_selected` (0 missing mmCIF); **all 16 train PDBs are already removed by P4 (0 survive P4)**.
- **`P4_ZERO_LEAKAGE_CERTIFIED = false`:** `3,744` P4 survivors still have **251** PDBs with ligand `ECFP4 >= 0.85` (100 exact SMILES, 141 InChIKey) and **87** with high-identity local domain (`fident >= 0.50, alnlen >= 50`) vs the 5 eval cohorts.
- Candidate **`P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50`** retains **3,413 / 4,269 (79.95%)** complexes, **1,375** MMseqs2 clusters, **2,243** InChIKeys, and **1,270** Murcko scaffolds.

## 4. Owner Decision Required Before Lock-1 Build or R4.1 Training
1. **Option A (`pre-2021` strict window):** Extend temporal window earlier than `2021-01-01` under strict zero-leakage until projected realized clusters `>= 150`.
2. **Option B (`2021-01-01` strict window, `N >= 100` / target `120+`):** Approve `2021-01-01T00:00:00Z` under `strict_current_g4_scope` (clears `HARD_MIN = 100` in all scenarios, `123.3` median).
3. **Option C (explicit contract amendment):** Authorize `verified_g4_scope` (`132.7–155.4` in `2021–2025`) and/or deterministic homomeric symmetric-copy primary-chain extraction (keeping `occupancy=1.0`, non-covalent, PB 0.3.1 100%, zero-leakage unchanged).
