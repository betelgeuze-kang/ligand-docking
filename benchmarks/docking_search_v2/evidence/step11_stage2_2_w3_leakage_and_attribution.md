# Step 11 Stage 2.2 · W3 Leakage, Binding-Chain Attribution & Final Cluster Engine

- **Schema:** `betelgeuze.step11_stage2_2_leakage_and_attribution/1.0.0`
- **Generated (UTC):** `2026-12-27T07:28:02.000267Z`
- **Status:** `COMPLETED`
- **Guards:** `locked_v1_exists=False`, `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`
- **Claim flags:** all five `False`.
- **Zero-Torch runtime:** `True`; network calls = `0`, mmCIF downloads = `0`.

## 1. W2 structural/PB funnel and attribution

- Manifest entries: **1,801** (479 preliminary clusters when frozen manifest is used).
- PB-passing structures: **573**; non-PB-passing: **1,228** `{'posebusters_rejected': 50, 'structural_rejected': 1178}`.
- Binding-chain batch attribution: total **1,801**, assigned **573**, unknown **1,228**; among PB-pass: assigned **573** (single-cluster **554**, multi-cluster interface **19**), unknown **0**.

## 2. Zero-leakage gates (governing strict scope)

| Gate | PB-passing structures | Notes |
|---|---:|---|
| Full-chain Span B `< 0.30` (strict scope) | rejected **0** | Span A sens. 202, local sens. 412, global pairwise 225 |
| Full-chain Span B `< 0.30` (verified sens.) | rejected **0** | global pairwise 145 |
| Binding-site gapped `< 0.40` | rejected **81** | true crystal 15, fallback `PARTIAL_3D_SITE_UNVERIFIED` 77, missing 0 |
| Ligand ECFP4 `< 0.85` / exact = 0 (strict) | excluded **0** | exact SMILES 0, exact InChIKey 0, ECFP4>=0.85 0, PDB overlap 0 |
| LIT-PCBA streaming scan | bad ligands **47** | rows scanned **1,565,523** / declared **1,565,523**; invalid rows **0**; exact SMILES 42, exact InChIKey 0, ECFP4>=0.85 47 |

## 3. Eligibility funnel and denominator conservation

- PB-passing: **573**
- Governing policy (`strict_protocol_v2_verbatim`): Span B `< 0.30` + Global Pairwise `< 0.30` (§5.2) + Verbatim Gapped Site `< 0.40` (§5.3)
- Governing rejected union: **296**
- Clean eligible Stage 2.2 pool (strict Protocol v2 verbatim): **277**
- Verified-scope sensitivity clean among PB: **361** (strict-clean also verified-clean: **277**)
- All denominator conservation assertions: `True`

### Independent Post-Eligibility Graph Rebuild Matrix (All 8 Policy Tiers)

| Policy Tier | Clean | Rebuilt K_realized | Stale Survival | Graph Δ | Lock-1 Status |
|---|---:|---:|---:|---:|---|
| `strict_protocol_v2_verbatim` | 277 | **101** | 101 | +0 | `HARD_MIN_MET_TARGET_NOT_MET` |
| `global_pairwise_plus_stage15_site_cov` | 299 | **106** | 106 | +0 | `HARD_MIN_MET_TARGET_NOT_MET` |
| `span_b_plus_verbatim_site` | 445 | **166** | 166 | +0 | `TARGET_MET_PENDING_OTHER_GATES` |
| `span_b_plus_stage15_site_cov` | 486 | **178** | 178 | +0 | `TARGET_MET_PENDING_OTHER_GATES` |
| `span_a_plus_stage15_site_cov` | 311 | **130** | 130 | +0 | `HARD_MIN_MET_TARGET_NOT_MET` |
| `span_a_and_global_plus_verbatim_site` | 240 | **96** | 96 | +0 | `BLOCKED_HARD_MIN_NOT_MET` |
| `local_strict_plus_verbatim_site` | 131 | **36** | 36 | +0 | `BLOCKED_HARD_MIN_NOT_MET` |
| `strict_protocol_v2_verbatim_excl_external_non1801` | 225 | **96** | 96 | +0 | `BLOCKED_HARD_MIN_NOT_MET` |

## 4. Post-eligibility independent binding-chain clusters

- **K_realized = 101** independent novel binding-chain clusters.
- Reference-linked final clusters remaining: **0**; reference-linked structures excluded: **0**.
- Selected representatives (one per cluster, outcome-blind order): **101**.
- Preliminary cluster mapping: 0 clean structures = **378**, exactly 1 = **63**, >=2 = **38**; split prelim clusters = **0**, merged final clusters = **0**.

## 5. Contract-bound 3-state Lock-1 classification (NON-SEALING)

- **Status:** `HARD_MIN_MET_TARGET_NOT_MET`
- **N = 101** (hard min `100`, target `150`), `lock1_sealing_allowed = False`, `requires_protocol_amendment_with_new_digest = True`.
- **Governing protocol contract:** Protocol v2.1 amendment `0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8` (`protocol_sha256 = 0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8`, `protocol_version = 2.1.0-draft-amendment`); parent Protocol v2 lineage `fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1`.
- `locked_v1_exists = False`, `vault_sealed = False`, `STAGE2_TRAINING_AUTHORIZED = False`, all five claim flags `False`, `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`.

## 6. Bidirectional P4/P5b clean-training-corpus cross-leakage audit

| Training corpus | Train PDBs | Exact PDB overlap | Exact ligand SMILES | Exact ligand InChIKey | ECFP4>=0.85 | Span B hits (fwd) | Span B hits (rev) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `P4` | 3,744 | 0 | 0 | 0 | 0 | 0 | 0 |
| `P5b` | 3,413 | 0 | 0 | 0 | 0 | 0 | 0 |

Local/domain sensitivities (candidate-side counts, forward P4/P5b):

- `P4`: local>=0.30 192, domain>=0.30&aln>=50 92, high-domain>=0.50&aln>=50 0.
- `P5b`: local>=0.30 184, domain>=0.30&aln>=50 84, high-domain>=0.50&aln>=50 0.

## 7. Guardrails and limitations

- Research-discovery eligibility gate evidence only: no network, mmCIF downloads, docking, model training/inference, RMSD evaluation, GPU, or Torch was used by W3.
- Lock-1 is NOT sealed; locked_v1/ is absent, vault_sealed is False, STAGE2_TRAINING_AUTHORIZED is False, G4/G6 remain BLOCKED, and all five claim flags remain False.
- The 4,775 full-chain fallback rows in protected_site_targets.fasta are honestly labelled PARTIAL_3D_SITE_UNVERIFIED; no certified 3D-site zero-leakage claim is made for that portion.
- LIT-PCBA TSV library rows provide ligand_id and smiles only; exact canonical isomeric SMILES matching enforces exact structure identity (and direct InChIKey comparison is performed whenever an inchikey column is present).
- P4/P5b cross-leakage imposes no training authorization; any overlap counts are reported honestly and the future owner-approved Lock-1/training gate remains outstanding.
