# Step 11 Stage 2.2 · W3 Leakage, Binding-Chain Attribution & Final Cluster Engine

- **Schema:** `betelgeuze.step11_stage2_2_leakage_and_attribution/1.0.0`
- **Generated (UTC):** `2026-12-27T05:39:54.852125Z`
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
| Binding-site gapped `< 0.40` | rejected **39** | true crystal 10, fallback `PARTIAL_3D_SITE_UNVERIFIED` 31, missing 0 |
| Ligand ECFP4 `< 0.85` / exact = 0 (strict) | excluded **0** | exact SMILES 0, exact InChIKey 0, ECFP4>=0.85 0, PDB overlap 0 |
| LIT-PCBA streaming scan | bad ligands **47** | rows scanned **1,565,523** / declared **1,565,523**; invalid rows **0**; exact SMILES 42, exact InChIKey 0, ECFP4>=0.85 47 |

## 3. Eligibility funnel and denominator conservation

- PB-passing: **573**
- Governing rejected union: **87**
- Clean eligible Stage 2.2 pool: **486**
- Verified-scope sensitivity clean among PB: **501** (strict-clean also verified-clean: **486**)
- Stricter full-chain sensitivities (remaining clean / final clusters): global pairwise **299 / 106**, Span A **311 / 130**, local strict **140 / 39**.
- All denominator conservation assertions: `True`

## 4. Post-eligibility independent binding-chain clusters

- **K_realized = 178** independent novel binding-chain clusters.
- Reference-linked final clusters remaining: **0**; reference-linked structures excluded: **0**.
- Selected representatives (one per cluster, outcome-blind order): **178**.
- Preliminary cluster mapping: 0 clean structures = **304**, exactly 1 = **102**, >=2 = **73**; split prelim clusters = **3**, merged final clusters = **0**.

## 5. Contract-bound 3-state Lock-1 classification (NON-SEALING)

- **Status:** `TARGET_MET_PENDING_OTHER_GATES`
- **N = 178** (hard min `100`, target `150`), `lock1_sealing_allowed = False`, `requires_protocol_amendment_with_new_digest = False`.
- `locked_v1_exists = False`, `vault_sealed = False`, `STAGE2_TRAINING_AUTHORIZED = False`, all five claim flags `False`, `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`.

## 6. Bidirectional P4/P5b clean-training-corpus cross-leakage audit

| Training corpus | Train PDBs | Exact PDB overlap | Exact ligand SMILES | Exact ligand InChIKey | ECFP4>=0.85 | Span B hits (fwd) | Span B hits (rev) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `P4` | 3,744 | 0 | 0 | 0 | 0 | 0 | 0 |
| `P5b` | 3,413 | 0 | 0 | 0 | 0 | 0 | 0 |

Local/domain sensitivities (candidate-side counts, forward P4/P5b):

- `P4`: local>=0.30 392, domain>=0.30&aln>=50 208, high-domain>=0.50&aln>=50 36.
- `P5b`: local>=0.30 379, domain>=0.30&aln>=50 191, high-domain>=0.50&aln>=50 25.

## 7. Guardrails and limitations

- Research-discovery eligibility gate evidence only: no network, mmCIF downloads, docking, model training/inference, RMSD evaluation, GPU, or Torch was used by W3.
- Lock-1 is NOT sealed; locked_v1/ is absent, vault_sealed is False, STAGE2_TRAINING_AUTHORIZED is False, G4/G6 remain BLOCKED, and all five claim flags remain False.
- The 4,775 full-chain fallback rows in protected_site_targets.fasta are honestly labelled PARTIAL_3D_SITE_UNVERIFIED; no certified 3D-site zero-leakage claim is made for that portion.
- LIT-PCBA TSV library rows provide ligand_id and smiles only; exact canonical isomeric SMILES matching enforces exact structure identity (and direct InChIKey comparison is performed whenever an inchikey column is present).
- P4/P5b cross-leakage imposes no training authorization; any overlap counts are reported honestly and the future owner-approved Lock-1/training gate remains outstanding.
