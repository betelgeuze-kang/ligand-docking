# Step 11 Stage 2.2.2 · Integrated Eligibility Audit & Central Verification Summary

**Lock-1 remains blocked.** W3 classified the prescreen only. After rejecting newly discovered hits, the diagnostic rebuild yields **40 clusters** (`BLOCKED_HARD_MIN_NOT_MET`). The remaining pairs have not been exhaustively checked.

- **Schema:** `betelgeuze.step11_stage2_2_eligibility_summary/1.2.0`
- **Generated (UTC):** `2026-12-27T07:49:09.340689Z`
- **Status:** `COMPLETED_NON_SEALING`
- **Protocol v2.1 SHA-256:** `0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8`
- **Parent Protocol v2 SHA-256:** `fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1`
- **Primary Governing Policy:** `strict_protocol_v2_verbatim` (Protocol v2 §5.2 Global Pairwise `< 0.30` + §5.3 Verbatim Gapped Site `< 0.40`)
- **Guards:** `locked_v1_exists=False`, `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`, all five `claim_flags=False`.

## 1. End-to-End Denominator-Conserving Funnel (1,801 Option A Candidates)

| Stage | Count | Conservation / Notes |
|---|---:|---|
| Frozen Option A population (`2015-01-01..2026-12-23`) | **1,801** | **479** preliminary Span B clusters |
| mmCIF structure acquisition | **1,801** | download_failed = `0` |
| Crystallography & ligand quality gate | **623** | cryst_failed = `1,178` (`34.59%` pass) |
| External PoseBusters 0.3.1 (`dock & redock`) | **573** | pb_failed = `50` (`91.97%` conditional, **`196 / 479`** prelim clusters; **57** rescued by non-first sorted entry) |
| Binding-chain attribution (`<= 5.0 A`) | **573** | unknown = `0` |
| **W3 prescreen only (Protocol v2 §5.2+§5.3 Verbatim)** | **277** | rejected union = `296` (global pairwise `225`, verbatim site `81`, LIT-PCBA `51`, Span B `0`, strict ligand `0`, PDB `0`) |
| **W3 prescreened clusters (`strict_protocol_v2_verbatim`)** | **101** | `0` reference-linked, `0` final unknown -> **`HARD_MIN_MET_TARGET_NOT_MET`** |
| Extended Exploratory Tier (`span_b_plus_stage15_site_cov`) | **486 / 178** | Omits §5.2 global pairwise & adds Stage 1.5 site coverage; requires explicit owner protocol amendment if adopted |

## 2. Independent Post-Eligibility Graph Rebuild Matrix (All 8 Policy Tiers — P1-02 Resolved)

Every row below removes that policy's rejected structures FIRST and rebuilds the Span B connected-component graph, contract attribution, and outcome-blind representatives from scratch.

| Policy Tier | Clean | Rebuilt K_realized | Stale Survival | Graph Δ | >=100 Hard Min | >=150 Target | Lock-1 Status |
|---|---:|---:|---:|---:|:---:|:---:|---|
| `strict_protocol_v2_verbatim` | 277 | **101** | 101 | +0 | PASS | MISS | `HARD_MIN_MET_TARGET_NOT_MET` |
| `global_pairwise_plus_stage15_site_cov` | 299 | **106** | 106 | +0 | PASS | MISS | `HARD_MIN_MET_TARGET_NOT_MET` |
| `span_b_plus_verbatim_site` | 445 | **166** | 166 | +0 | PASS | PASS | `TARGET_MET_PENDING_OTHER_GATES` |
| `span_b_plus_stage15_site_cov` | 486 | **178** | 178 | +0 | PASS | PASS | `TARGET_MET_PENDING_OTHER_GATES` |
| `span_a_plus_stage15_site_cov` | 311 | **130** | 130 | +0 | PASS | MISS | `HARD_MIN_MET_TARGET_NOT_MET` |
| `span_a_and_global_plus_verbatim_site` | 240 | **96** | 96 | +0 | MISS | MISS | `BLOCKED_HARD_MIN_NOT_MET` |
| `local_strict_plus_verbatim_site` | 131 | **36** | 36 | +0 | MISS | MISS | `BLOCKED_HARD_MIN_NOT_MET` |
| `strict_protocol_v2_verbatim_excl_external_non1801` | 225 | **96** | 96 | +0 | MISS | MISS | `BLOCKED_HARD_MIN_NOT_MET` |

- **Two-tier overlap disclosure:** `strict_protocol_v2_verbatim` (`277` structures / `101` clusters) is strictly nested (`True`) inside `span_b_plus_stage15_site_cov` (`486` structures / `178` clusters); `97` representative PDBs are shared. They are overlapping tiers, NOT independent cohorts.
- **Binding-site rule separation (P0-02):** Protocol v2 §5.3 verbatim (`gapped_identity >= 0.40`) rejects **81** (`15` true crystal + `77` `PARTIAL_3D_SITE_UNVERIFIED` fallback) vs Stage 1.5 coverage rule **39** (Δ = `42`).
- **Non-`prior_g4` protected pool separation (P1-04):** `existing772`/`priority313` PDB self-matches = `147`; Span B hits decompose into exact same-PDB self = `28`, intra-1,801 pool siblings = `162`, external non-1,801 unsealed discovery candidates = `87` (rebuilt `K = 96` if additionally excluded).

## 3. Comparison vs Stage 2.1 Pre-Registered Yield Forecast (P1-03 Resolved)

- Stage 2.1 median forecast (`empirical rho = 0.3352`, modeled on Span B + Stage 1.5 site rule): **160.09** clusters (`95% PI = [141, 179]`, `P(K >= 150) = 86.15%`, `P(K >= 100) = 100.00%`)
- Extended Span B apples-to-apples realized yield: **178** clusters (error `+17.91`, inside 95% PI = **`True`**)
- W3 prescreened Protocol v2 yield (includes §5.2 global pairwise + §5.3 verbatim site): **101** clusters (inside Span-B-modeled 95% PI = `False`)
- Stage 2.2 empirical within-cluster structural+PB correlation: `pair_weighted_rho = 0.4787`

## 4. Bidirectional P4 / P5b Training Corpus Cross-Leakage Audit (277 W3 prescreen survivors)

| Corpus | Train PDBs | Exact PDB | Exact SMILES | Exact InChIKey | ECFP4>=0.85 | Span B (fwd/rev) | Local>=0.30 | Domain>=0.30 (aln>=50) | High-Domain>=0.50 (aln>=50) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `P4` | 3,744 | 0 | 0 | 0 | 0 | 0/0 | 192 | 92 | **0** |
| `P5b` | 3,413 | 0 | 0 | 0 | 0 | 0/0 | 184 | 84 | **0** |

## 5. Stage 2.2.2 Critical Audit Findings (P1-08 Exposure & P1-06 Global Pairwise Completeness)

- **P1-08 Machine-Verifiable Exposure Audit (`ZERO_EXPOSURE_CLAIM_REFUTED_FOR_FULL_EXTERNAL_POOL_FAIL_CLOSED`):** The 87 affected PB-passing candidates have `0` training / `0` eval / `0` strict `prior_g4` overlaps, but the full 875 non-1,801 `existing772`/`priority313` pool has **`8` training, `16` eval canonical (with RMSD outcomes), and `68` strict `prior_g4`** overlaps (`7`/21 matched external targets inside `prior_g4`). Verdict: **`OWNER_POLICY_DECISION_REQUIRED_LOCK1_NOT_SEALABLE`**.
- **P1-06 Global Pairwise Completeness Audit (`expanded_permissive_and_composition_audited`):** W3's `K=101` certifies **`prescreened_global_pairwise`** ONLY. Expanded permissive MMseqs2 + stratified composition-bounded Biopython alignment discovered **`1,566` missed `global_pairwise >= 0.30` pairs** affecting **`140/277`** clean structures and **`62/101`** representatives (diagnostic rebuild on 137 survivors **`K = 40`**; uniform-random empirical miss rate `3.55%`, CP95 upper bound `4.31%`). 601,955 pairs remain unaligned. This is not an exhaustive result.

## 6. Central Independent Verification Checks

- All **64 / 64** cross-worker provenance, denominator conservation, Protocol v2 prescreen consistency, 8-tier independent graph rebuild, Stage 2.1 forecast non-null/probability-bound validation, Stage 2.2.2 W1/W2 binding, v1/v2 immutability, Zero-Torch, and non-sealing checks: **PASS**.
