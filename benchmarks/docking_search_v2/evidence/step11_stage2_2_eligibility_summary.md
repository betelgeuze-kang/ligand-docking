# Step 11 Stage 2.2.1 · Integrated Eligibility Audit & Central Verification Summary

- **Schema:** `betelgeuze.step11_stage2_2_eligibility_summary/1.1.0`
- **Generated (UTC):** `2026-12-27T07:28:02.896529Z`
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
| **Primary Governing Zero-Leakage (Protocol v2 §5.2+§5.3 Verbatim)** | **277** | rejected union = `296` (global pairwise `225`, verbatim site `81`, LIT-PCBA `51`, Span B `0`, strict ligand `0`, PDB `0`) |
| **Primary Rebuilt Independent Clusters (`strict_protocol_v2_verbatim`)** | **101** | `0` reference-linked, `0` final unknown -> **`HARD_MIN_MET_TARGET_NOT_MET`** |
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
- Strict Protocol v2 verbatim realized yield (includes §5.2 global pairwise + §5.3 verbatim site): **101** clusters (inside Span-B-modeled 95% PI = `False`)
- Stage 2.2 empirical within-cluster structural+PB correlation: `pair_weighted_rho = 0.4787`

## 4. Bidirectional P4 / P5b Training Corpus Cross-Leakage Audit (277 Strict Verbatim Clean Pool)

| Corpus | Train PDBs | Exact PDB | Exact SMILES | Exact InChIKey | ECFP4>=0.85 | Span B (fwd/rev) | Local>=0.30 | Domain>=0.30 (aln>=50) | High-Domain>=0.50 (aln>=50) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `P4` | 3,744 | 0 | 0 | 0 | 0 | 0/0 | 192 | 92 | **0** |
| `P5b` | 3,413 | 0 | 0 | 0 | 0 | 0/0 | 184 | 84 | **0** |

## 5. Central Independent Verification Checks

- All **51 / 51** cross-worker provenance, denominator conservation, Protocol v2 verbatim compliance, 8-tier independent graph rebuild, Stage 2.1 forecast non-null validation, v1/v2 immutability, Zero-Torch, and non-sealing checks: **PASS**.
