# Step 11 Stage 2.2 · Integrated Eligibility Audit & Central Verification Summary

- **Schema:** `betelgeuze.step11_stage2_2_eligibility_summary/1.0.0`
- **Generated (UTC):** `2026-12-27T05:43:49.361586Z`
- **Status:** `COMPLETED_NON_SEALING`
- **Protocol v2.1 SHA-256:** `0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8`
- **Parent Protocol v2 SHA-256:** `fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1`
- **Guards:** `locked_v1_exists=False`, `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`, all five `claim_flags=False`.

## 1. End-to-End Denominator-Conserving Funnel (1,801 Option A Candidates)

| Stage | Count | Conservation / Notes |
|---|---:|---|
| Frozen Option A population (`2015-01-01..2026-12-23`) | **1,801** | **479** preliminary Span B clusters |
| mmCIF structure acquisition | **1,801** | download_failed = `0` |
| Crystallography & ligand quality gate | **623** | cryst_failed = `1,178` (`34.59%` pass) |
| External PoseBusters 0.3.1 (`dock & redock`) | **573** | pb_failed = `50` (`91.97%` conditional, **`196 / 479`** prelim clusters; **57** rescued by non-first sorted entry) |
| Binding-chain attribution (`<= 5.0 A`) | **573** | unknown = `0` |
| Governing zero-leakage & LIT-PCBA (`1,565,523` rows) | **486** | rejected union = `87` (site gapped `39`, LIT-PCBA `51`, strict full-chain Span B `0`, strict ligand `0`, PDB overlap `0`) |
| **Final independent binding-chain clusters (`K_realized`)** | **178** | `0` reference-linked, `0` final unknown, `3` prelim splits, `0` merges |

## 2. Lock-1 3-State Contract Classification (NON-SEALING)

- **Status:** `TARGET_MET_PENDING_OTHER_GATES` (`K_realized = 178`, `HARD_MIN_N = 100`, `TARGET_N = 150`)
- `lock1_sealing_allowed = False` (no vault sealing performed; requires explicit owner decision and resolution of domain-asymmetry policy below).

## 3. Comparison vs Stage 2.1 Pre-Registered Yield Forecast

- Stage 2.1 median forecast (`empirical rho = 0.3352`): **None** clusters (`95% PI = None`, `P(K >= 150) = None`)
- Stage 2.2 realized governing Span B yield: **178** clusters (`inside 95% PI = False`)
- Stage 2.2 empirical within-cluster structural+PB correlation: `pair_weighted_rho = 0.4787`

## 4. Critical Scientific Sensitivity — Full-Chain Domain-Length Asymmetry

> Under governing Protocol v2.1 Span B (fident>=0.30 AND min(qcov,tcov)>=0.80), K_realized=178 exceeds TARGET_N=150. However, Span B permits single-domain or truncated constructs sharing high sequence identity over one full domain with a longer/shorter prior_g4 chain (e.g., 344/688 aa or 369/478 aa at 100% identity). Tightening full-chain exclusion to Span A (max(qcov,tcov)>=0.80) yields 130 clusters, global_pairwise<0.30 yields 106 clusters, and requiring BOTH Span A and global_pairwise<0.30 yields 101 clusters (all >=100 hard min, all <150 target). This domain-asymmetry trade-off MUST be explicitly resolved before any future Lock-1 sealing.

| Full-Chain Novelty Rule (strict `prior_g4` scope) | Clean Structures | Independent Clusters | >= 100 Hard Min | >= 150 Target |
|---|---:|---:|:---:|:---:|
| **Governing Protocol v2.1: Span B** (`min(qcov,tcov)>=0.80`) | **486** | **178** | PASS | **PASS** |
| Stricter Sensitivity: **Span A** (`max(qcov,tcov)>=0.80`) | 311 | **130** | PASS | MISS |
| Stricter Sensitivity: **Global Pairwise `< 0.30`** | 299 | **106** | PASS | MISS |
| Combined Stricter: **Span A AND Global Pairwise `< 0.30`** | 260 | **101** | PASS | MISS |
| Extreme Sensitivity: **Local Strict `< 0.30`** (unrestricted) | 140 | 39 | MISS | MISS |

- Binding-site `4,775` fallback rows remain conservatively labelled **`PARTIAL_3D_SITE_UNVERIFIED`** (`10` true crystal + `31` fallback = `39` site rejections; no-coverage diagnostic `81`).

## 5. Bidirectional P4 / P5b Training Corpus Cross-Leakage Audit (486 Clean Pool)

| Corpus | Train PDBs | Exact PDB | Exact SMILES | Exact InChIKey | ECFP4>=0.85 | Span B (fwd/rev) | Local>=0.30 | Domain>=0.30 (aln>=50) | High-Domain>=0.50 (aln>=50) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `P4` | 3,744 | 0 | 0 | 0 | 0 | 0/0 | 392 | 208 | 36 |
| `P5b` | 3,413 | 0 | 0 | 0 | 0 | 0/0 | 379 | 191 | 25 |

## 6. Central Independent Verification Checks

- All **19 / 19** cross-worker provenance, denominator conservation, v1/v2 immutability, Zero-Torch, and non-sealing checks: **PASS**.
