# Sealed-R5 Lock-1 Preregistration Protocol v2.1 Amendment — DRAFT AMENDMENT

- **Status:** `DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL` (this is a proposed fail-closed amendment, **not** a seal or approval).
- **Protocol version:** `2.1.0-draft-amendment`.
- **Stage:** `STEP11_STAGE2_2_W1_PROTOCOL_V2_1_AMENDMENT`.
- **Schema:** `betelgeuze.sealed_r5_protocol_v2_1_amendment/1.0.0`.
- **Canonical `protocol_v2_1_sha256`:** `0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8` (`benchmarks/docking_search_v2/evidence/step11_stage2_2_w1_protocol_v2_1_contract.json`, 58,332 B, file SHA-256 `e51a4273d185cf09808f13142a5e903a7ce5b96552d0f443c4504e3f034a2dcc`; contract `valid = true`, `digest_verified = true`).
- **Parent Protocol v2 contract (preserved untouched):** `protocol_sha256 = fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1`, `benchmarks/docking_search_v2/evidence/step11_stage2_sealed_r5_protocol_v2_contract.json` (file SHA-256 `c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54`, 54,230 B).
- **Historical documents (100% untouched):**
  - Protocol v1: `docs/protocols/SEALED_R5_PREREGISTRATION.md` (SHA-256 `6743f3d296c278595f142af58793e60c5a512bbcb63d0c1ca84dfc7e2f95b195`, 8,275 B).
  - Protocol v2: `docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md` (SHA-256 `2654269a6fe06a42503c4c4d9993042898239c9c5483706500d1cf0af7740cba`, 58,099 B).
- **Lock-1 / vault state:** `locked_v1_exists = false`, `vault_sealed = false`, `sealed_r5_manifest_sha256 = null`. No Lock-1 seal exists or is authorized by this draft.
- **Governance state:** `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `STAGE2_TRAINING_AUTHORIZED = false`, `stage2_training_authorized = false`. All five claim flags remain `false`: `claim_safe = false`, `calibrated = false`, `scientifically_validated = false`, `scientific_validity_green = false`, `product_qualified = false`.
- **Zero-run guard:** drafting this amendment performed **0** network calls, **0** mmCIF downloads, **0** docking runs, **0** model training/inference runs, **0** RMSD evaluations, **0** GPU jobs, and **0** Torch imports (`sys.modules["torch"] = None` verified).

---

## 1. Scope: Temporal Lower-Bound Amendment ONLY

Protocol v2.1 amends **ONLY** the temporal lower bound of Protocol v2:

| Parameter | Protocol v2 (parent) | Protocol v2.1 amendment |
|---|---|---|
| Temporal lower bound (`window_start_utc`) | `2021-01-01T00:00:00Z` | **`2015-01-01T00:00:00Z`** |
| Frozen snapshot upper bound (`window_end_utc`) | `2026-12-23T00:00:00Z` | `2026-12-23T00:00:00Z` (unchanged) |
| Allowed candidate windows | `2025-01-01` … `2021-01-01` | `2025-01-01`, `2024-01-01`, `2023-01-01`, `2022-01-01`, `2021-01-01`, `2020-01-01`, `2019-01-01`, `2018-01-01`, `2017-01-01`, `2016-01-01`, `2015-01-01` |
| Non-temporal filters / invariants | Frozen | **100% identical (ZERO weakening)** |
| `amendment_scope` | — | `TEMPORAL_LOWER_BOUND_EXTENSION_ONLY_2015_01_01` |
| `non_temporal_invariants_unchanged` | — | `true` |

The temporal window is a snapshot-inclusive window bounded by `rcsb_accession_info.initial_release_date >= 2015-01-01T00:00:00Z` and `<= 2026-12-23T00:00:00Z`. The candidate date range is the **only** protocol degree of freedom changed. Any change to a non-temporal invariant, target, endpoint, or claim status requires a new explicit owner-approved preregistration and new canonical digest.

### 1.1 Non-temporal invariants carried over verbatim (no weakening)

The v2.1 contract copies the complete Protocol v2 invariant sections unchanged:

- **Structural / ligand / crystallography:** `exptl.method == "X-RAY DIFFRACTION"`; `resolution_combined <= 2.5 Å`; `R_free <= 0.28`; ligand occupancy exactly `1.0`; no altloc; single binding site; no covalent `_struct_conn`; complete CCD heavy atoms; heavy atoms `10–60`; MW `150–750 Da`; rotatable bonds `0–15`; fully specified stereo; single fragment; `PoseBusters 0.3.1` requiring 100% PASS on all boolean checks for BOTH `dock` and `redock`.
- **Zero-leakage (`strict_current_g4_scope` governing):** prior exclusion universe 21,548 PDB IDs / 7,050 ligand SMILES / 7,312 InChIKeys / 4,775 full-chain sequences / 5,083 site sequence rows; full-chain Span B identity `< 0.30` with bidirectional span coverage `>= 0.80`; gapped crystal binding-site identity `< 0.40` (5.0 Å heavy-atom contact cutoff); ligand Morgan ECFP4 (radius 2, 2048 bits) Tanimoto `< 0.85`; exact InChIKey/SMILES/PDB overlap `= 0`; **LIT-PCBA streaming scan over exactly 1,565,523 ligand rows across 10 targets**; fail-closed union over all contacting chains; no filter weakening.
- **Cohort diversity:** `hard_min_independent_clusters = 100`, `target_independent_clusters = 150`, `max_complexes_per_independent_cluster = 1`, `cluster_attribution_policy = "binding_chain_anchored_5A_heavy_atom"`, multi-cluster leakage rule `union_fail_closed_all_contacting_clusters`.
- **SAP:** one single primary endpoint (`top1_pb_valid_rmsd_le_2A`, exact two-sided McNemar vs frozen `smina --cpu 4`, `alpha = 0.05`, zero multiplicity penalty); five pre-registered secondary endpoints controlled by Holm-Bonferroni at FWER `0.05`; embedded conditional and unconditional exact McNemar power/MDE grids; `effect_size_power_reality_disclosure`; no exploratory promotion.
- **Lock-2 / training boundary:** `single_shot_lock2_auto_demotion = true` with target `historical_holdout_reassessment`; `require_lock1_freeze_before_r41_training = true`; clean training corpus cross-leakage gate remains mandatory before R4.1.
- **Governance:** all five claim flags `false`; `G4_STATUS = BLOCKED`; `G6_STATUS = BLOCKED`; `STAGE2_TRAINING_AUTHORIZED = false`; `locked_v1_exists = false`; `vault_sealed = false`.

---

## 2. Quantitative Justification: Stage 2.1 Option A

Stage 2.1 Option A (`benchmarks/docking_search_v2/evidence/step11_stage2_1_option_a.json`, SHA-256 `7e15a836a578f81274c5a5f3562974053c5a41d75aa7b732da30373ee954a2e3`, 111,824 B) is an outcome-blind metadata/sequence feasibility audit under the governing `strict_current_g4_scope` and Span B with all non-temporal filters unweakened:

| Quantity | 2021–2026 (parent v2) | 2015–2026 (Option A / v2.1) | Change |
|---|---:|---:|---:|
| Preliminary clusters (Span B) | 311 | **479** | `+168` (`+54.0%`) |
| Candidate entries | 1,079 | **1,801** | `+722` (`+66.9%`) |
| Component digest (`component_sha256`) | `d86f87be…` | `055f9cea98afb56adb2a814b8807c3f1f86e251e2a29a88b926b2837aadca270` | — |

Yield projection sensitivity using the historical selected-2800 pair-weighted binary correlation **`rho = 0.3352`** (exact `0.3352278514288797`; 483 entries / 162 passed / 125 groups / 3,370 unordered pairs) in the empirical-median scenario:

- **Empirical median:** `E[K] = 160.1` (`95% PI: 141–179`), `P(K >= 150) = 86.15%`, `P(K >= 100) = 100.0%`.
- **Optimistic:** `P(K >= 150) = 99.58%`.
- **Conservative (honest caveat):** `P(K >= 150) = 17.60%`, `E[K] = 140.7` (`95% PI: 122–159`).
- **Local-strict sensitivity (honest caveat):** only **110** preliminary clusters would remain under the local-strict exclusion rule (`span_a = 379`, `span_b = 479`), leaving expected yield below target under realistic correlation.
- **Temporal novelty caveat (honest):** extending the lower bound to 2015 admits older structures, so pre-2021 entries may have substantially reduced temporal novelty relative to a 2021+ cutoff; the extension does not guarantee novelty of final eligible clusters and does not convert a model-conditional projection into realized yield.
- **Model-conditional caveat:** all `E[K]`/prediction-interval/tail values assume shared entry pass rates, independent clusters, exchangeable entries within each preliminary cluster, and Beta-Binomial within-cluster correlation. They omit parameter uncertainty, model misspecification, and cross-cluster dependence; `E[K] < 150` does not mathematically rule out realized `N >= 150`, and realized `N` is determined only by the full Lock-1 pipeline.

Because `2015-01-01` lies outside Protocol v2's allowed `2021-01-01..2025-01-01` candidate windows, adopting it requires this explicit fail-closed **Protocol v2.1 amendment** with new canonical `protocol_v2_1_sha256` before any Lock-1 build or sealing.

---

## 3. Mandatory Stage 2.2 Full-1,801 Evaluation Rule

The frozen Stage 2.2 population manifest is `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/frozen_population_1801_manifest.json` (SHA-256 `a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b`, 1,670,324 B; schema `betelgeuze.step11_stage2_2_frozen_population_1801/1.0.0`; window `2015_2026_snapshot`; component SHA-256 `055f9cea98afb56adb2a814b8807c3f1f86e251e2a29a88b926b2837aadca270`).

Frozen population summary: `benchmarks/docking_search_v2/evidence/step11_stage2_2_w1_population_freeze.json` (53,670 B, file SHA-256 `cebea7df141bdf49ab50efc3c87c4f1b73994325b17e3bd2985a373f33a61131`, 1,801 PDB IDs across 2015–2026, 479 preliminary clusters, denominator conservation `1801 = sum(year counts) = sum(k * count_k)`). No raw sequences or raw structures are committed.

Mandatory contract fields in `stage2_2_evaluation_mandate` are all `true`:

1. **`preserve_all_1801_original_candidates = true`** — every one of the 1,801 original candidates is retained for evaluation; none may be silently dropped or pre-substituted.
2. **`forbid_single_representative_early_cluster_elimination = true`** — it is **strictly forbidden** to select one representative per preliminary cluster early and discard the remaining entries before structural, PoseBusters, attribution, and zero-leakage eligibility are evaluated. All 1,801 original candidates must pass through the full Lock-1 eligibility pipeline.
3. **`recompute_final_clusters_after_structural_pb_attribution_leakage = true`** — final independent binding-chain clusters are recomputed **only after** full structural, PoseBusters 0.3.1, binding-chain attribution (`binding_chain_anchored_5A_heavy_atom`), and zero-leakage eligibility over the entire evaluated population. Preliminary clusters are NOT final eligibility units and must never be used to eliminate entries early.
4. **`frozen_population_manifest_sha256 = a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b`** binds the contract to the exact frozen manifest.

Fail-closed exclusion or `UNKNOWN_BINDING_CHAIN_CLUSTER` handling remains mandatory at final evaluation; no fail-open fallback or filter weakening is permitted.

---

## 4. Three-State Lock-1 Approval Gate (unchanged, bound to v2.1 digest)

`N` is the final number of independent novel binding-chain clusters under governing `strict_current_g4_scope` after the full Lock-1 pipeline. The classifier `classify_lock1_cluster_count_status_v2_1()` validates the v2.1 contract, reads both thresholds from it, and records its `protocol_v2_1_sha256`. Callers cannot lower either threshold; legacy `hard_min`/`target` arguments may only confirm `100`/`150`.

| Final clean `N` | Required status | `lock1_sealing_allowed` | Action |
|---|---|---|---|
| `N < 100` | `BLOCKED_HARD_MIN_NOT_MET` | `false` | Do not seal; report shortfall; never weaken filters. |
| `100 <= N < 150` | `HARD_MIN_MET_TARGET_NOT_MET` | `false` | Hard minimum met, target not met; do not seal under default `TARGET_N = 150`; a different target requires a new explicit signed protocol amendment and new digest. |
| `N >= 150` | `TARGET_MET_PENDING_OTHER_GATES` | `false` while draft; eligible only after all other gates pass | Verify crystallography, PoseBusters 0.3.1 (`dock` and `redock`), zero-leakage, attribution, provenance, and explicit `owner_approval`; seal only if every gate passes. |

While the contract status is `DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL`, `lock1_sealing_allowed` is **always `false`**, regardless of `N`, and `locked_v1_exists` / `vault_sealed` remain `false`.

---

## 5. Digest Provenance & Approval Gate Tracker

- Canonical contract schema: `betelgeuze.sealed_r5_protocol_v2_1_amendment/1.0.0`; contract JSON 58,332 B, file SHA-256 `e51a4273d185cf09808f13142a5e903a7ce5b96552d0f443c4504e3f034a2dcc`; `protocol_v2_1_sha256 = 0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8`.
- Parent binding: `parent_protocol_v2_sha256 = fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1`; parent source file SHA-256 `dcb47d54135551a009fd68afab423f098a1aed38bbb6e76ec63fb8b583e65305`; parent contract file SHA-256 `c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54`.
- Option A evidence binding: SHA-256 `7e15a836a578f81274c5a5f3562974053c5a41d75aa7b732da30373ee954a2e3`, 111,824 B.
- The validator is fail-closed: it rejects any weakened structural/ligand/PoseBusters/zero-leakage threshold, lowered `hard_min`/`target`, altered `option_a_evidence_binding`, disabled full-1,801 or post-eligibility recomputation mandate, changed 3-state machine, true claim flags, governance flip, or unallowed window (`2014-01-01`), even if an attacker recomputes the digest. It also rejects any digest mismatch.

| Gate / item | Owner | Status |
|---|---|---|
| Protocol v2.1 temporal amendment approval (`2015-01-01` lower bound) | Owner | **PENDING (`DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL`)** |
| Frozen 1,801 / 479 Stage 2.2 population manifest & summary | W1 (read-only) | **FROZEN (`a751eb77…`, `055f9cea…`)** |
| Sealed-R5 Lock-1 build & freeze | Authorized Stage-2 execution | **BLOCKED / NOT RUN** |
| Cross-leakage gate vs clean training corpus | Post-Lock-1 | **BLOCKED / NOT RUN** |
| R4.1 clean training | Not authorized | **BLOCKED / NOT RUN** |
| Lock-2 single-shot evaluation | Not authorized / `locked_v1/` absent | **BLOCKED / NOT RUN** |
