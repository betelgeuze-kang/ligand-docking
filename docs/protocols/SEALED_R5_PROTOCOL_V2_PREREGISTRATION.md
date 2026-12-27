# Sealed-R5 Lock-1 Preregistration Protocol v2 — DRAFT PROPOSAL

- **Status:** `DRAFT_PROPOSAL_PENDING_OWNER_APPROVAL`
- **Lock-1:** **NOT sealed**; `locked_v1/` **does not exist** (`locked_v1_exists = false`); `vault_sealed = false`; `sealed_r5_manifest_sha256 = null`.
- **Version:** Protocol v2 draft (`v0.13.0-beta` repo context; base commit `c4e2d263c9d88db1d0509fb85e7424ba37f46f72`, Stage 2.0.2 integrated branch `feat/step11-stage2-sealed-r5-protocol-v2` combining W1 + W2 + W3).
- **Canonical Contract Digest (Stage 2.0.2):** `protocol_sha256 = fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1` (`benchmarks/docking_search_v2/evidence/step11_stage2_sealed_r5_protocol_v2_contract.json`, file SHA-256 `c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54`, 54,230 B, schema `betelgeuze.sealed_r5_protocol_v2_contract/1.0.0`, `valid = true`, `digest_verified = true`). The Stage 2.0.1 draft digest `08ae62410db7a4dd1b47b320629dc19966fbe45d821a57ea0b1fca5217d9dea2` is superseded. The prior Stage 2.0 draft digest `cf8b1e26d19da27231cbb002fec1ba19b564296cef9bc7a44822bd6b32431da7` is **superseded**.
- **Historical v1 record (preserved 100% untouched):** `docs/protocols/SEALED_R5_PREREGISTRATION.md` (SHA-256 `6743f3d296c278595f142af58793e60c5a512bbcb63d0c1ca84dfc7e2f95b195`, 8,275 bytes). This v2 draft does **not** modify v1 or any Stage 1.4/1.5 evidence/cache; v1 remains the frozen historical record of the `BLOCKED_HARD_MIN_NOT_MET` result.
- **Claim flags (all `False`):** `claim_safe = false`, `calibrated = false`, `scientifically_validated = false`, `scientific_validity_green = false`, `product_qualified = false`.
- **Governance status:** `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `STAGE2_TRAINING_AUTHORIZED = false`.
- **Zero-run / non-sealing guard:** no Sealed-R5 docking, rescoring, model training, model inference, RMSD evaluation, GPU job, mmCIF download, Torch import, or vault seal was performed to draft this protocol. W1 reused frozen local RCSB metadata + MMseqs2 `15-6f452` (`<= 2` threads) caches with 0 network calls; W2 ran pure-stdlib contract/SAP verification; W3 ran read-only local MMseqs2 `15-6f452` (`<= 2` threads) + RDKit P4/P5b residual-leakage audit.
- **Approval gate:** this document is a proposal, not a seal. Stage 2.0.2 W1, W2, and W3 sync blocks are now injected and SHA-256-verified. Explicit **owner policy decision & approval** is required before any Lock-1 build or training action because W1 Stage 2.0.2 proved that neither true calendar `2021–2025` nor snapshot-inclusive `2021–2026` reaches expected `E[K] >= 150` under governing `strict_current_g4_scope` Span B, and even `K >= 100` is not guaranteed under moderate-to-high within-cluster correlation (`rho >= 0.50`).

---

## 1. Executive Summary and Non-Negotiable Invariants

Protocol v1 searched only entries released on or after `2025-01-01T00:00:00Z` under non-weakened structural, ligand, crystallography, PoseBusters 0.3.1, and zero-leakage filters. Its audited strict-scope clean result was **at most 66 independent span clusters (Span B single policy; 68 across the union of all five evaluated policies)**, below BOTH the hard minimum 100 and the target 150–180. Protocol v2 therefore expands the **temporal window only** while freezing every non-temporal filter at v1 strength or stricter. The temporal scope is explicitly two-level and never conflated: Protocol v2 audits **true calendar release years** (`2021–2025`, i.e. `2021-01-01T00:00:00Z <= initial_release_date < 2026-01-01T00:00:00Z`) separately from the **frozen snapshot window** (`2021–2026`, i.e. entries from `2021-01-01T00:00:00Z` through the frozen `snapshot_max_initial_release_date`); `2026` entries present in the frozen snapshot are reported as `2026`/snapshot-window entries and are **NEVER** counted as calendar year `2025`. No filter is weakened, no duplicate counting is allowed, and no Lock-1 seal exists until the §4.1 3-state gate reaches `TARGET_MET_PENDING_OTHER_GATES` (`N >= 150` under default `TARGET_N = 150`) and all other gates pass with an audited clean manifest (states `N < 100` and `100 <= N < 150` never permit sealing).

Non-negotiable rules:

1. **No filter weakening.** Thresholds, ligand rules, crystallography rules, PoseBusters 0.3.1 pass rules, zero-leakage exclusion universe, and multiplicity-controlled analysis are identical to v1 or stricter.
2. **Temporal expansion only.** The candidate query date window is the only protocol degree of freedom relaxed in v2; it is frozen once by owner-approved W1 feasibility evidence and never tuned after outcomes. True calendar release years (`2021–2025`, strictly `< 2026-01-01T00:00:00Z`) and the frozen snapshot window (`2021–2026` through the frozen `snapshot_max_initial_release_date`) are always reported separately; `2026` snapshot entries are never conflated into calendar year `2025`.
3. **Fail-closed governance.** Missing/unknown contacts, missing sequences, missing coordinates, unparseable ligands, ambiguous chain attribution, or incomplete downloads cause exclusion or `BLOCKED`, never a silent pass.
4. **Single primary endpoint.** Exactly one primary endpoint and one primary hypothesis test (`alpha = 0.05`, exact two-sided McNemar) on one complex per independent binding-chain cluster.
5. **Single-shot Lock-2.** Sealed-R5 Lock-1 may be unlocked once for one locked evaluation; any repeat evaluation automatically demotes the cohort to `historical_holdout_reassessment`.
6. **Clean training boundary.** No R4.1 training occurs until Protocol v2 approval, Sealed-R5 Lock-1 freeze, and a bidirectional cross-leakage gate between the frozen Lock-1 and the final clean training corpus all pass with explicit owner authorization.

---

## 2. Why Protocol v2 Is Required (Exact v1 Shortfall)

### 2.1 v1 audited shortfall (strict current G4 scope)

Under the governing `strict_current_g4_scope` and the five evaluated selection policies, Stage 1.4/1.5 audited the full unified post-2025 candidate pool (772 existing PB-pass + 232 priority-313 + 10 undownloaded-366 representatives = 1,014 PDB-deduplicated entries) and reported:

| v1 quantity | Exact value |
|---|---:|
| Target independent clusters | 150–180 (target **150**) |
| Hard minimum | 100 |
| Single-policy maximum (Span B, `span_sensitivity_B_118`) | **66** independent span clusters (deficit **84**) |
| Union across all five evaluated selection policies | **68** independent span clusters (173 clean candidates; local union 52; deficit **82**) |
| Official Sealed-R5 locked complexes | **0** |
| Result | `PROTOCOL_V1_AUDITED_POOL_AND_EVALUATED_POLICIES_BELOW_150_REQUIRES_PROTOCOL_V2_OR_NEW_SOURCE` |

The 68-cluster union is an evaluated-policy union, **not** a single official protocol count; the single-policy maximum is 66. The audited pool is also incomplete at the structural level: only 39 representative structures of the 366 prefilter-passing undownloaded entries were downloaded/audited, leaving 327 entries without structural-level audit. Even the contract-change sensitivity `verified_g4_scope` (NOT applied; governing default remains `strict_current_g4_scope`) gives at most 74 span / 55 local clean clusters, still below 150.

### 2.2 2024 sensitivity under the fixed v1 pool and evaluated policies

The PR #654 Thread 4 recomputation (after fixing the 2024 query FASTA empty-sequence bug) of the metadata/sequence-only 2024 sensitivity produced:

| 2024 sensitivity quantity (metadata + sequence only, NOT applied) | Exact value |
|---|---:|
| 2024 entries matching date window | 6,426 |
| 2024 prefilter-passing entries / ligands | 1,513 / 1,540 |
| 2024 raw sequence occurrences / unique sequences | 8,482 / 3,958 (3,375 new vs 2025+prior) |
| Novel independent 2024 clusters (total) | 759 |
| Novel 2024 clusters with prefilter-passing entries (potential additions) | **65** (106 entries) |

The following **conditional upper bounds** apply only to the fixed audited 2025+ pool in §2.1 plus the fixed 2024 sensitivity pool, under `strict_current_g4_scope`. They hold the evaluated selection policies, reference universe, clustering and attribution rules fixed. Assume the baseline counts do not increase through reassignment and the only additions come from the 65 novel clusters represented by 106 entries. Counting at most one clean representative per cluster and allowing every cluster to survive gives

- Span B maximum of **66 + 65 = 131 < 150**
- five-policy union maximum of **68 + 65 = 133 < 150** (sensitivity only)
- required fractions of the 65 clusters for Span A, Span B and the union of `86/65 = 132.31%`, `84/65 = 129.23%` and `82/65 = 126.15%`, respectively.

The 2024 sensitivity used metadata and sequences only (0 mmCIF downloads, no PoseBusters or leakage audit). Actual survival is unknown. Reaching 150 by adding only these clusters is impossible under the stated assumptions. Neither bound applies to a different pool, a new policy or a recomputed cluster graph. Protocol v2 evaluates earlier years while retaining the filters.

---

## 3. Frozen Non-Weakened Structural, Ligand, Crystallography & PoseBusters 0.3.1 Invariants

Every v1 invariant below is carried into v2 **100% identical** (or stricter where explicitly noted). Any proposed change to a non-temporal invariant requires a new owner-approved preregistration and invalidates this draft; it cannot be slipped into a temporal expansion.

| # | Domain | Frozen v1 rule | Protocol v2 rule | Relation |
|---:|---|---|---|---|
| 1 | RCSB query endpoint | RCSB Search API v2 `https://search.rcsb.org/rcsbsearch/v2/query` | Identical | identical |
| 2 | Experimental method | `exptl.method == "X-RAY DIFFRACTION"` | Identical | identical |
| 3 | Resolution | `rcsb_entry_info.resolution_combined <= 2.5` Å | Identical | identical |
| 4 | Non-polymer presence | `rcsb_entry_info.nonpolymer_entity_count >= 1` | Identical | identical |
| 5 | Temporal cutoff | `rcsb_accession_info.initial_release_date >= 2025-01-01T00:00:00Z` | Two-level window never conflated (see §4): **true calendar release years `2021–2025`** (`initial_release_date >= 2021-01-01T00:00:00Z` AND `< 2026-01-01T00:00:00Z`) audited separately from the **frozen snapshot window `2021–2026`** (`initial_release_date >= 2021-01-01T00:00:00Z` through frozen `snapshot_max_initial_release_date = 2026-12-23T00:00:00Z`); `2026` entries are never conflated into `2025`; selected lower-bound cutoff `selected_cutoff` frozen once (synced in §4.2; owner decision required for `>= 150`) | **only temporal relaxation** |
| 6 | R-free | `R_free <= 0.28`; missing/unparseable R_free fails closed | Identical | identical |
| 7 | Ligand identity | CCD non-polymer entity, RDKit-valid, single fragment | Identical | identical |
| 8 | Ligand size/rotors | Heavy atoms 10–60; MW 150–750 Da; rotatable bonds 0–15 | Identical | identical |
| 9 | Ligand elements | Allowed organic elements only; metals/other disallowed for selected drug-like ligand | Identical | identical |
| 10 | Ligand stereochemistry | Fully specified tetrahedral chirality and double-bond stereochemistry | Identical | identical |
| 11 | Excluded co-ligands | Common solvents, buffers, ions, cofactors, sugars, lipids excluded (same exclusion set as v1) | Identical | identical |
| 12 | Ligand occupancy | Ligand occupancy exactly 1.0 | Identical | identical |
| 13 | Ligand altloc | No alternate locations (`altloc` absent/blank) on selected ligand instance | Identical | identical |
| 14 | Ligand instance count | Exactly one chosen ligand residue instance / single binding site | Identical | identical |
| 15 | Coordinates | All selected ligand/receptor coordinates finite | Identical | identical |
| 16 | Covalency | Non-covalent: no covalent `_struct_conn` involving the selected ligand | Identical | identical |
| 17 | Atom completeness | Heavy atom count 10–60 and complete ligand atom inventory vs CCD definition | Identical | identical |
| 18 | External PoseBusters | PoseBusters **0.3.1** crystal self-check requiring **100% PASS on all boolean checks** for **BOTH** `PoseBusters(config="dock")` and `PoseBusters(config="redock")`; RDKit sanitize success and template atom match required | Identical | identical |
| 19 | Data license / raw data | RCSB PDB data CC0 1.0; raw candidates/mmCIF/sequences remain in persistent vault only, never committed to git | Identical | identical |
| 20 | Zero-leakage universe | Full strict current G4 + prior exclusion universe and all v1 leakage gates (§5) | Identical gates; newly added multi-year candidate/pool sets are **added to** the exclusion universe fail-closed | identical or stricter |
| 21 | Cluster attribution | v1 used deterministic outcome-blind representative selection; P2-01 noted multi-cluster ambiguity | v2 adds binding-chain-anchored attribution rule (§6) on `<=5.0 Å` ligand-contacting chains with failure-closed `UNKNOWN` handling | **stricter** |
| 22 | Claim flags | All five claim flags `False`; no automatic Stage 2 | Identical | identical |

---

## 4. Multi-Year Temporal Window Policy & Feasibility Evidence

### 4.1 Policy

Protocol v2 replaces the single-year v1 cutoff with a **pre-registered multi-year temporal policy** that explicitly separates **true calendar release years** (`2021–2025`) from the **frozen snapshot window** (`2021–2026` through the frozen `snapshot_max_initial_release_date`). The two scopes are never conflated:

- **True calendar release years `2021–2025`:** `2021-01-01T00:00:00Z <= initial_release_date < 2026-01-01T00:00:00Z`. Every calendar-year count/table is strictly bounded below `2026-01-01T00:00:00Z`. Entries released in calendar `2026` are **NOT** part of `2021–2025` and are **NEVER** counted as `2025`.
- **Frozen snapshot window `2021–2026`:** `initial_release_date >= 2021-01-01T00:00:00Z` up to and including the frozen `snapshot_max_initial_release_date` recorded in W1's Stage 2.0.1 evidence. The frozen snapshot may contain both `2025` and `2026` release entries; the exact `2025` vs `2026` split must be reported separately in §4.2 before any cutoff/window decision. Snapshot-window counts and calendar-bounded counts are distinct labels and must never be mixed to claim a `2021–2025` calendar result.
- The candidate query window is frozen by a single lower bound `selected_cutoff` on `rcsb_accession_info.initial_release_date` plus the frozen upper bound (`snapshot_max_initial_release_date`, no future entries; no per-outcome year cherry-picking). It is **selected once** before any Lock-1 build, based only on outcome-blind Stage 2.0.1 W1 metadata/sequence cluster feasibility, and recorded verbatim in the Lock-1 manifest and vault provenance.
- All candidates inside the declared window are processed by the identical v1 non-temporal filters (Table §3). Years are **not** silently skipped or selectively re-downloaded after seeing leakage/PoseBusters outcomes; any re-query requires a new preregistration and new protocol hash.
- The selected lower-bound cutoff must be one of the pre-declared candidate cutoffs evaluated in W1's Stage 2.0.1 feasibility table (`2025-01-01`, `2024-01-01`, `2023-01-01`, `2022-01-01`, `2021-01-01` as ISO release-date lower bounds), and must project **>= 150 independent binding-chain clusters** under default `TARGET_N = 150` and the governing `strict_current_g4_scope` with all v1 filters unweakened and the binding-chain-anchored attribution rule (§6). A projection that reaches 150 only under the non-governing `verified_g4_scope`, or only by weakening any filter or counting reference-linked clusters as novel, is **NOT acceptable**.
- W1 estimates of `E[K]`, 95% prediction intervals and tail probabilities are **conditional model projections**, not upper bounds on realized yield. Each scenario assumes a shared entry pass probability `p_entry`, a fixed within-cluster correlation `rho` and independent cluster survival events given those parameters and the observed cluster sizes. Exact convolution captures random survival under this model. The intervals omit parameter uncertainty, model misspecification and dependence across clusters. An expectation below 150 can coexist with positive `P(K>=150)`.
- The actual count `N` is determined only by the full Lock-1 pipeline (prefilter → download → crystallography → PoseBusters 0.3.1 → zero-leakage → attribution → one-per-cluster selection). Hard minimum `N = 100` is necessary but **not sufficient** under the default target `150`; the preregistered target is never lowered post hoc.
- If no evaluated cutoff projects `>= 150` clean independent binding-chain clusters under strict scope, Lock-1 cannot be sealed under the default policy (`lock1_sealing_allowed = false`); Protocol v2 does not authorize a weakened fallback. An owner may change the target only through an explicit signed protocol amendment with a new `protocol_sha256`.

#### 4.1.1 Lock-1 3-state approval gate (never conflate `N < 100`, `100 <= N < 150`, `N >= 150`)

`N` is the number of independent **novel** binding-chain clusters under governing `strict_current_g4_scope` after the full Lock-1 pipeline and all fail-closed exclusions. The three states are mutually exclusive and their status strings must be reported verbatim:

| Lock-1 clean result | Required status | `lock1_sealing_allowed` | Required action |
|---|---|---:|---|
| `N < 100` | `BLOCKED_HARD_MIN_NOT_MET` | `false` | Do not seal; report hard-minimum shortfall; do not weaken filters. |
| `100 <= N < 150` | `HARD_MIN_MET_TARGET_NOT_MET` | `false` (under default `TARGET_N = 150`) | Hard minimum met but target not met; do not seal under the default target; sealing requires an explicit signed protocol amendment with a new `protocol_sha256` adopting a different target. |
| `N >= 150` | `TARGET_MET_PENDING_OTHER_GATES` | eligible only after all other gates pass | Verify crystallography, PoseBusters 0.3.1 (`dock` and `redock` 100% PASS), zero-leakage, binding-chain attribution, and provenance gates; eligible to seal only if all pass. |

- The count classifier validates the contract, reads both thresholds from it and records its digest. A caller cannot override either threshold. A changed target requires an amended contract and matching state machine.
- `100 <= N < 150` must never be reported as `BLOCKED_HARD_MIN_NOT_MET`, never as ready to seal, and `N < 100` must never be reported as target-not-met-only. Lock-1 evidence records the status string verbatim together with `N`, `TARGET_N = 150`, `HARD_MIN_N = 100`, and `lock1_sealing_allowed`.

### 4.2 W1 multi-year feasibility evidence (SYNCED — Stage 2.0.1)

<!-- BEGIN SYNCED_S201_FROM_W1 -->
Synced from `benchmarks/docking_search_v2/evidence/step11_stage2_w1_protocol_v2_feasibility.json` (SHA-256 `ae8a49caf3c2df647e47ba04d605bcbe54fbc0cd72f6bfb0699dd189e405bc01`, 1,265,108 B) and `.md` (SHA-256 `478860bd54510967741d4eec6d519c99a2042aa7423218b2e06f05cfbd2d14bb`), pinned MMseqs2 `15-6f452` (binary SHA-256 `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`, `<= 2` threads, 0 mmCIF downloads, 0 network calls on Stage 2.0.1 local cache recomputation).

#### True `initial_release_date` year split & frozen snapshot boundary (P0-01 resolved)
- **`snapshot_max_initial_release_date`:** `2026-12-23T00:00:00Z` (`no_2026_entries_in_calendar_windows = true`; 2026 entries such as `13XL`, `13XM`, `13XS`, `13XU` are strictly routed to `2026` and excluded from all `*_calendar` windows).
- **Post-2025 frozen cache split:** **`2025` = 7,151 raw / 1,465 prefilter-passing**; **`2026` = 6,995 raw / 1,701 prefilter-passing** (`53.7271%` of post-2025 prefilter pool); total `14,146` raw / `3,166` prefilter-passing.
- **Per-year true release counts (raw / prefilter-passing):** `2021`: `6,284 / 1,303`; `2022`: `6,938 / 1,628`; `2023`: `6,817 / 1,513`; `2024`: `6,426 / 1,513`; `2025`: `7,151 / 1,465`; `2026` (snapshot through `2026-12-23`): `6,995 / 1,701`.
- **Unaudited 327/366 post-2025 entries:** **0** novel independent clusters under governing `strict_current_g4_scope` Span B (**1** under `verified_g4_scope`).

#### Calendar-bounded (`2021–2025`) vs Snapshot-inclusive (`2021–2026`) exact yield distribution & correlation sensitivity (P1-01 resolved)
Computed via exact deterministic Beta-Binomial cluster survival `q_i(rho)` + exact Poisson-Binomial DP convolution (no Monte Carlo noise) across intra-cluster correlation `rho in {0.0, 0.25, 0.50, 0.75, 1.0}` (`p_entry` strict Span B: `0.1899` cons. / `0.2214` median / `0.2473` opt.).

| Window | Scope (Span B) | Novel entries / clusters | Scenario | `rho = 0.0` `E[K]` (95% PI) | `rho = 0.0` `P(K>=100 / 120 / 150)` | `rho = 0.5` `E[K]` (95% PI) | `rho = 0.5` `P(K>=100)` | `rho = 1.0` `E[K]` (95% PI) |
|---|---|---:|---|---|---|---:|---:|---|
| **`2021_2025_calendar`** | `strict_current_g4_scope` | 829 / **262** | conservative | 89.61 `[77, 103]` | 0.0729 / 8.5e-06 / 1.6e-17 | 66.62 `[53, 80]` | 2.3e-06 | 49.75 `[38, 62]` |
| **`2021_2025_calendar`** | `strict_current_g4_scope` | 829 / **262** | empirical-median | **99.96 `[87, 114]`** | **0.5235 / 0.0027 / 2.3e-12** | **76.58 `[63, 91]`** | **0.00090** | **58.00 `[45, 71]`** |
| **`2021_2025_calendar`** | `strict_current_g4_scope` | 829 / **262** | optimistic | 108.05 `[94, 122]` | 0.8882 / 0.0528 / 4.4e-09 | 84.61 `[70, 99]` | 0.0228 | 64.80 `[51, 79]` |
| `2021_2025_calendar` | `verified_g4_scope` (sens.) | 939 / 299 | empirical-median | 118.85 `[104, 134]` | 0.9956 / 0.4634 / 2.9e-05 | 90.79 `[76, 106]` | 0.1313 | 68.21 `[54, 83]` |
| **`2021_2026_snapshot`** | `strict_current_g4_scope` | 1,079 / **311** | conservative | 110.94 `[97, 125]` | 0.9413 / 0.1227 / 1.8e-07 | 80.96 `[66, 96]` | 0.0080 | 59.05 `[46, 73]` |
| **`2021_2026_snapshot`** | `strict_current_g4_scope` | 1,079 / **311** | empirical-median | **123.29 `[109, 138]`** | **0.9994 / 0.6907 / 0.00031** | **92.97 `[78, 109]`** | **0.2023** | **68.85 `[55, 83]`** |
| **`2021_2026_snapshot`** | `strict_current_g4_scope` | 1,079 / **311** | optimistic | 132.91 `[118, 148]` | 1.0000 / 0.9613 / 0.0155 | 102.61 `[87, 119]` | 0.6480 | 76.92 `[62, 92]` |
| `2021_2026_snapshot` | `verified_g4_scope` (sens.) | 1,249 / 353 | empirical-median | 147.27 `[132, 163]` | 1.0000 / 0.9998 / 0.3897 | 110.26 `[94, 127]` | 0.8987 | 80.53 `[66, 96]` |

- **W1 Stage 2.0.1 Verdict (`PROTOCOL_V2_NO_WINDOW_THROUGH_2021_HAS_RHO0_EXPECTED_EK_GE_150_SPAN_B_STRICT; 150_IS_NOT_MATHEMATICALLY_RULED_OUT; 2021_SNAPSHOT_WINDOW_CLEARS_120_EXPECTED_YIELD_MARGIN_MEDIAN_ONLY`):**
  - Neither calendar `2021–2025` nor snapshot-inclusive `2021–2026` reaches expected `E[K] >= 150` under governing `strict_current_g4_scope` Span B (`P(K>=150) = 0.00031` median / `0.0155` optimistic at `rho=0` for `2021_2026_snapshot`). Expected yield `E[K] < 150` does **not** mathematically rule out `K >= 150`, and conversely **even `K >= 100` is NOT guaranteed under moderate-to-high intra-cluster correlation (`rho >= 0.50`)** (`P(K>=100) = 20.2%` median for `2021_2026_snapshot`, `0.09%` for `2021_2025_calendar`).
  - Therefore **Option A (extending temporal window pre-2021 under strict non-weakened filters and zero-leakage)** is the primary candidate to evaluate next before deciding Lock-1 approval.
<!-- END SYNCED_S201_FROM_W1 -->

---

## 5. Zero-Leakage Exclusion Universe

All exclusion checks are mandatory and fail-closed. A candidate passing some channels but failing any single channel is excluded; the Lock-1 manifest must record per-candidate pass/fail and exact counts for every channel.

### 5.1 Governing scope vs sensitivity scope

| Scope | Status | PDB IDs | Canonical ligand SMILES | Ligand InChIKeys | Full-chain target sequences | Site-target sequence rows |
|---|---|---:|---:|---:|---:|---:|
| `strict_current_g4_scope` | **GOVERNING DEFAULT** (verdicts and Lock-1 eligibility) | **21,548** | **7,050** | **7,312** | **4,775** | **5,083** |
| `verified_g4_scope` | Contract-change sensitivity, **NOT applied**, reported separately only | 4,928 | 5,727 | 6,048 | 3,590 | 3,898 |

- `strict_current_g4_scope` = non-G4 prior cohorts (4,473 PDB IDs, 5,478 canonical SMILES, 5,758 InChIKeys) ∪ full raw G4 BindingDB pool (`G4-BindingDB-pool`: **17,075** PDB IDs, **1,810** ligand canonical SMILES/InChIKeys, **1,263** chain sequence hashes), reproducing `ref_ligands.json` (7,050 canonical SMILES / 7,312 InChIKeys) exactly.
- `verified_g4_scope` = non-G4 prior ∪ (verified-455 PDB subset: 455 PDBs / 448 sequence hashes / 280 canonical SMILES / 349 InChIKeys; plus clean-71 groups: 71 groups / 79 PDBs / 57 canonical SMILES / 33 target sequence hashes). It is a sensitivity only and cannot be used to declare Lock-1 eligible.
- The protected reference universe additionally records combined protected references: 5,982 full target sequence occurrences, 6,261 site target sequence occurrences, 7,870 canonical SMILES, 8,136 InChIKeys, 22,565 reference PDB IDs; all are part of the exclusion audit trail. All previously evaluated post-2025 candidate/pool sets (e.g., 1,014 unified PB-pass entries; 11,346 undownloaded entries with 366 prefilter-passing) and any newly constructed multi-year W1 pools are unioned into the exclusion universe fail-closed and SHA-256-bound.

### 5.2 Full-chain sequence leakage

- **Span B (governing full-chain rule):** MMseqs2 `15-6f452` easy-search comparison against the full exclusion sequence universe (`strict_current_g4_scope` + newly added prior-year pools). A hit with **`fident >= 0.30` AND span coverage `>= 0.80` on BOTH query and target** (`core.is_full_chain_hit`) is a full-chain match and rejects the candidate. Clean requires no qualifying full-chain hit (full-chain identity `< 0.30`). Coverage uses exact aligned-span formula `(end - start + 1) / sequence_length`, never gap-inflated `alnlen / len`.
- **Span A sensitivity:** identical full-chain Span B hit predicate paired with the shorter-mode crystal-site base rule; reported separately from Span B and never substituted for Span B or mixed to inflate counts.
- **Local sensitivity:** local hits with `fident >= 0.30` regardless of coverage (`--min-seq-id 0.25 -c 0.0 --cov-mode 0 -s 7.5 --max-seqs` high enough to avoid truncation, `-e` permissive) are additionally quantified/reported as sensitivity, together with `--seq-id-mode 1` shorter-length-normalized local and independent global pairwise verification (`identities / max(1, min(len_a, len_b)) >= 0.30` rejection). A candidate must not be certified clean if any governing full-chain/global verification rejects it; discrepancies are reported, not hidden.
- **Threshold provenance:** pinned MMseqs2 binary `15-6f452`, binary SHA-256 `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`, query/target FASTA SHA-256 recorded before search, search command/flags/threads/output SHA-256 in evidence. CPU-polite cap for audit runs: `MAX_MMSEQS_THREADS = 2`.

### 5.3 Gapped crystal binding-site leakage (`< 0.40`)

- For each candidate and each reference with retained experimental coordinates, the binding site is the set of polymer residues having any non-hydrogen polymer heavy atom at Euclidean distance `<= 5.0 Å` from any selected-ligand heavy atom in the deposited crystal structure.
- Gapped binding-site alignment uses MMseqs2 `15-6f452` with `qaln,taln` output; gapped identity is exact identical non-gap columns in `qaln/taln` divided by `alnlen` (length invariant asserted). A binding-site identity **`>= 0.40`** rejects; clean requires `< 0.40`.
- True crystal 3D site references are available for **308** unique sites (Sealed-R3-180 and Sealed-R4-Drug-120, `VERIFIED_3D_CRYSTAL_COORDS`). For prior/G4 cohorts whose coordinates are not persistent, the frozen v1 conservative fallback uses **4,775** full-chain reference sequences marked `UNKNOWN` (`PARTIAL_3D_SITE_UNVERIFIED`); no certified 3D-site zero-leakage claim is made for the fallback portion, and the caveat is carried forward unchanged.

### 5.4 Ligand leakage (`ECFP4 < 0.85`, exact IK/SMILES/PDB = 0)

- Compute RDKit canonical isomeric SMILES, full InChIKey, and Morgan ECFP4 (`radius = 2`, `2048` bits) fingerprint for every candidate ligand and every reference ligand (7,050 canonical SMILES / 7,312 InChIKeys in governing strict scope).
- **Reject** on exact canonical SMILES match, exact InChIKey match, **or Morgan ECFP4 Tanimoto `>= 0.85`** against any reference ligand; clean requires all `< 0.85` and exact overlap = 0.
- **PDB ID exact overlap must be 0** against the entire exclusion universe (21,548 PDBs strict scope plus all newly added prior-year pools).
- **LIT-PCBA streaming scan:** every candidate is scanned against the full LIT-PCBA ligand library, **1,565,523 ligand rows** across 10 targets (actives + decoys; v1 scan: 0 invalid rows), in streaming mode without dumping raw library data to git. Any exact SMILES/InChIKey overlap or ECFP4 Tanimoto `>= 0.85` rejects. A row count mismatch, truncated scan, or unparseable row fails closed.
- Diagnostic audit channels from W3's P4/P5 audit (Bemis-Murcko scaffold exact match and lower Tanimoto bands) are reported alongside but do not relax any v1 ligand gate; adding a stricter scaffold rule requires explicit owner approval and a new protocol hash.

---

## 6. Binding-Chain-Anchored Cluster Attribution Rule (Resolving P2-01)

P2-01 found 42 multi-cluster evaluation PDBs whose deterministic SHA-256 lexicographic cluster choice was outcome-blind but not biologically binding-chain-anchored. Protocol v2 resolves this with a pre-registered, deterministic, crystal-geometry-anchored rule applied before any evaluation and without seeing outcomes.

### 6.1 Contacting-chain determination (`<= 5.0 Å`)

1. Use only the deposited crystal structure and the single selected ligand residue instance fixed by Table §3 (occupancy 1.0, no altloc, single instance).
2. Let `C` be the set of **polymer chains** having at least one non-hydrogen polymer heavy atom whose Euclidean distance to any selected-ligand heavy atom is **`<= 5.0 Å`**. Waters, hetero/non-polymer residues, and hydrogens are excluded from polymer contact atoms; no minimization, hydrogen addition, docking, or model inference is used.
3. `C` and all contact counts are computed exclusively from crystal coordinates and chain/sequence metadata; results are frozen and SHA-256-recorded in the Lock-1 manifest.

### 6.2 Deterministic attribution and tie-break

- Compare PDB IDs after trimming and uppercasing, rejecting duplicate canonical IDs across the batch. Compare sequence SHA-256 values as 64 ASCII hexadecimal digits after trimming and lowercasing. Preserve the original PDB IDs and digest strings. Retain conflicting clusters for leakage review even when attribution fails.
- If coordinates, ligand heavy atoms, chain IDs, or any contacting chain's `cluster_id` / `seq_sha256` are missing/unresolvable, or if `C` is empty, the attribution is **`UNKNOWN_BINDING_CHAIN_CLUSTER`** (`UNKNOWN`) and the candidate is **fail-closed excluded** from Lock-1 clean manifest (never silently assigned or defaulted to a lexicographic all-chain hash).
- **Contradictory chain-contact inputs fail closed as `UNKNOWN_BINDING_CHAIN_CLUSTER`** and are **NEVER silently ignored**, deduplicated by last-write-wins, or defaulted. Any of the following individually forces `UNKNOWN_BINDING_CHAIN_CLUSTER` and exclusion from the clean manifest:
  - duplicate `auth_asym_id` among the candidate's contact records;
  - the same `seq_sha256` mapped to multiple `cluster_id` values;
  - logically contradictory contact measurements, for example `min_dist <= 5.0 Å` with `contact_atom_count == 0` (also `min_dist > 5.0 Å` with positive `contact_atom_count`/`contact_residue_count`, or positive `contact_residue_count` with `contact_atom_count == 0`);
  - missing/unparseable values in any required contact field.
- Contacting chains belonging to the **same** sequence cluster (e.g., homodimers) are first aggregated at the cluster level (`sum(contact_residue_count)`, `sum(contact_atom_count)`, `min(min_heavy_atom_distance_angstrom)`). If all contacting chains map to a single unique cluster, `attribution_mode = SINGLE_BINDING_CLUSTER`.
- If contacting chains span **>1** distinct clusters (`is_multi_cluster_interface = true`, `attribution_mode = MULTI_CLUSTER_INTERFACE_PRIMARY_CONTACT`), the primary analysis cluster is chosen by the deterministic biophysical tie-break order implemented in `step11_sealed_r5_protocol_v2_contract.py::assign_binding_chain_cluster()`:
  1. highest total `contact_residue_count` within `<= 5.0 Å`;
  2. highest total `contact_atom_count` within `<= 5.0 Å`;
  3. lowest `min_heavy_atom_distance_angstrom`;
  4. lexicographically smallest `(cluster_id, min_seq_sha256, min_auth_asym_id)` ONLY as final deterministic tie-breaker.
- The candidate is attributed to the independent sequence cluster (connected component) containing `c*`'s full-chain sequence in the Span B full-chain graph (`fident >= 0.30` AND span coverage `>= 0.80` on both sides, undirected connected components over all candidate + prior/reference sequences; deterministic component ID `sha256` of sorted member hashes). A component containing any sequence from the protected prior/G4 reference universe is **reference-linked**, not an independent novel cluster, and does not count toward N=150.
- If multiple clean Lock-1 candidates attribute to the same independent binding-chain cluster, pick exactly one representative for the primary analysis by outcome-blind deterministic order: `(resolution_combined ascending, R_free ascending, pdb_id lexicographically ascending)`. No outcome-dependent choice; all other complexes in the same cluster are excluded from the primary one-per-cluster analysis (case-level sensitivity may be reported separately as exploratory).

### 6.3 Union fail-closed leakage exclusion

- Single-chain attribution selects **only** the primary analysis unit; it does **not** narrow leakage screening.
- Every candidate is screened using the **union over ALL contacting chains `C`** (and all polymer chains for full-chain coverage): if **ANY** chain in `C` (or any polymer chain) triggers full-chain, gapped crystal binding-site, ligand, LIT-PCBA, or PDB-overlap rejection, the candidate is excluded. A clean contacting chain cannot rescue a multi-chain candidate with a leaking partner chain.
- Any `UNKNOWN` contact/attribution state triggers exclusion and is counted/reported; no fail-open fallback exists.
- The Lock-1 manifest must record per-candidate: contacting chain IDs, contact residue/atom counts, chosen chain, attribution cluster ID, reference-linked vs novel status, union-leakage pass/fail per channel, and any `UNKNOWN` flag.

---

## 7. Pre-Registered Statistical Analysis Plan (SAP)

### 7.1 Analysis set and single primary endpoint

- **Analysis unit:** Lock-1 primary analysis set = **one complex per independent binding-chain cluster** (as defined in §6), frozen in the Lock-1 manifest before any docking/evaluation. The analysis set is fixed by Lock-1; no post-hoc exclusions, no dropping failed docking/PB runs (failures count as primary endpoint failure = 0).
- **Single primary endpoint (only one):** **Top-1 `PB-Valid & RMSD <= 2.0 Å`**, where:
  - Top-1 = the top-ranked pose (rank 1 by frozen pipeline score ordering) produced by the locked Betelgeuze pipeline under its frozen settings;
  - `PB-Valid` = PoseBusters **0.3.1** `config="redock"` reports 100% PASS on all boolean checks for the pose against crystal ligand + receptor (same PB-Valid convention as Stage 1.5 evaluation; any PB/RDKit failure or missing audit = fail);
  - `RMSD <= 2.0 Å` = symmetry-corrected heavy-atom RMSD between Top-1 pose and crystal ligand (RDKit molecular graph matching; missing/uncomputable = fail).
- **Comparator:** frozen `smina --cpu 4` baseline with the preregistered v1-identical baseline command (`--scoring vina --exhaustiveness 4 --num_modes 5 --seed 7 --cpu 4` on identical prepared receptor/ligand inputs). If W2 sync identifies any previously frozen baseline detail, it must be recorded in the W2 block without changing the single primary endpoint.
- **Primary statistical test:** exact **two-sided McNemar** binomial test on paired binary outcomes across the analysis units; `b` = pipeline-only successes, `c` = smina-only successes; `p = min(1, 2 * sum_{k=0}^{min(b,c)} C(b+c, k) / 2^(b+c))` (p=1 when `b+c=0`). **Significance level `alpha = 0.05` (two-sided)**, applied to this **single** primary endpoint with **no multiplicity correction** (one endpoint, one test). `N` analysis units and `K` independent cluster units (K=N for primary set), successes, rates, delta percentage points, `b/c` discordant counts, exact `p`, and 95% CI must be reported. Superiority claim requires `p < 0.05` and positive delta; if smina is superior or `p >= 0.05`, no superiority claim is made.

### 7.2 Secondary family and multiplicity

- Secondary endpoints are analyzed only as a pre-declared **secondary family**, never substituted for the primary endpoint, and multiplicity-controlled with **Holm-Bonferroni step-down** at `family_wise_alpha = 0.05` across the declared `m = 5` secondary family frozen in `step11_sealed_r5_protocol_v2_contract.py`:
  1. `top3_pb_valid_rmsd_le_2A` (Top-3 `PB-Valid & RMSD <= 2.0 Å`);
  2. `cluster_macro_top1_rate` (cluster-macro equal-weighted Top-1 rate);
  3. `paired_cluster_bootstrap_95ci` (paired cluster bootstrap 95% CI);
  4. `single_cluster_pocket_only_sensitivity` (excluding multi-cluster interfaces);
  5. `ligand_flexibility_and_mw_strata` (pre-declared ligand flexibility and MW strata).
- Additional descriptive diagnostics (`Top-5 PB-Valid & RMSD <= 2.0 Å`, `Top-1 PB-Valid` alone, `Top-1 RMSD <= 2.0 Å` alone) are reported as non-claim descriptive breakdowns alongside the secondary family. Each hypothesis test uses exact two-sided McNemar pairing against frozen `smina --cpu 4`; Holm-Bonferroni adjusted p-values are computed in deterministic sorted order (ties broken lexicographically by endpoint ID). Any additional exploratory stratum (e.g., `BB_OVERLAP_NOT_DETECTED` vs `BB_OVERLAP`, affinity/ranking) is a **distinct exploratory family** with its own explicit `m` and multiplicity statement, never pooled into the primary or secondary claim. Affinity/ranking claims, if any, may use only assay-type-separated Kd or Ki (never pooled, no surrogate fallback), remain exploratory, and all claim flags remain `False` unless separately qualified.
- No alpha spending, no optional stopping, no interim peeking on Sealed-R5; the evaluation is single-shot.

### 7.3 W2 protocol digest and exact McNemar power/MDE tables (SYNCED — Stage 2.0.2)

<!-- BEGIN SYNCED_S201_FROM_W2 -->
Synced from `benchmarks/docking_search_v2/evidence/step11_stage2_sealed_r5_protocol_v2_contract.json` (file SHA-256 `c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54`, 54,230 B, schema `betelgeuze.sealed_r5_protocol_v2_contract/1.0.0`, `valid = true`, `digest_verified = true`):

- **`protocol_sha256` (Stage 2.0.2 canonical):** `fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1` (supersedes Stage 2.0 `cf8b1e26d19da27231cbb002fec1ba19b564296cef9bc7a44822bd6b32431da7`)
- **`W2_power_table_sha256`:** `8606ead5bed6a9922442bc71bcb366a3e160b544fd635e32e02b2c9b4608b2ca`
- **Design assumptions:** `power_analysis_unit = independent_binding_chain_cluster` (1 complex per independent binding-chain cluster), exact two-sided McNemar test vs `smina --cpu 4`, `alpha = 0.05`, `target_power = 0.80`, zero multiplicity penalty on the single primary endpoint, Holm-Bonferroni FWER `0.05` on the `m = 5` secondary family, all failures counted as 0. Both **conditional** (fixed `m = round(N * d)`) and **unconditional** (integrating over random `M ~ Binomial(N, d)`) exact MDEs are reported below:

| N (independent clusters) | Discordance `d` | Fixed `m = round(N*d)` | Conditional exact 80% MDE (`delta_pp`) | Unconditional exact 80% MDE (`M ~ Bin(N,d)`) | Normal-approx 80% MDE (`delta_pp`) |
|---:|---:|---:|---:|---:|---:|
| 100 | 0.15 | 15 | 10.28%p | 11.00%p | 10.85%p |
| 100 | 0.20 | 20 | 11.95%p | 12.77%p | 12.53%p |
| 100 | 0.25 | 25 | 13.48%p | 14.42%p | 14.01%p |
| 100 | 0.30 | 30 | 14.94%p | 15.85%p | 15.34%p |
| **150** | 0.15 | 22 | 9.53%p | 9.09%p | 8.96%p |
| **150** | 0.20 | 30 | 9.96%p | 10.58%p | 10.23%p |
| **150** | **0.25** | **38** | **11.55%p** | **11.78%p** | **11.36%p** |
| **150** | 0.30 | 45 | 12.71%p | 12.84%p | 12.53%p |
| 180 | 0.15 | 27 | 8.62%p | 8.36%p | 8.09%p |
| 180 | 0.20 | 36 | 9.65%p | 9.64%p | 9.34%p |
| 180 | 0.25 | 45 | 10.59%p | 10.71%p | 10.44%p |
| 180 | 0.30 | 54 | 11.49%p | 11.72%p | 11.44%p |
<!-- END SYNCED_S201_FROM_W2 -->

### 7.4 Power Reality & Intended-Use Disclosure

- With the default **`N = 150` independent binding-chain clusters** (1 complex per cluster), the exact two-sided McNemar 80%-power minimum detectable effect at discordance rate `d = 0.25` (`alpha = 0.05`) is approximately **`~11.5–12%p`** (exact `11.55%p`; normal approximation `11.36%p`; across `d = 0.20–0.30` the exact MDE is `~10.0–12.7%p`).
- Sealed-R5 is therefore **NOT powered to establish `2–3%p` incremental differences**: at `d = 0.25`, `alpha = 0.05`, 80% power, detecting a `+2%p` to `+3%p` difference requires roughly **`~2,181` to `~4,907` independent clusters** (normal approximation). For orientation at the same `d = 0.25`, `alpha = 0.05`, 80% power level, normal approximation requires about **`~785`** independent clusters for `+5%p`, **`~197`** for `+10%p`, and **`~88`** for `+15%p`.
- **Intended use:** Sealed-R5's realistic scientific role is (a) **confirming substantial accuracy gains (`>= 10–15%p`)** over the frozen `smina --cpu 4` comparator where present, and/or (b) **unbiased independent generalization estimation** on unseen binding-chain clusters. It is not designed or powered to establish small (`2–3%p`) incremental differences; any such underpowered superiority claim is prohibited and all five claim flags remain `False`.

---

## 8. Strict Execution Order & P4/P5 Clean Training Corpus Boundary

### 8.1 Mandatory ordered gates (no gate may be skipped or reordered)

1. **Protocol v2 Approval** — Stage 2.0.2 W1/W2/W3 sync blocks are injected and SHA-256-verified; canonical Stage 2.0.2 `protocol_sha256` (`fd2f031a...`) recorded; owner decides on the pre-2021 Option A feasibility extension / policy and signs off this draft (`DRAFT_PROPOSAL_PENDING_OWNER_APPROVAL` -> approved); v1 remains untouched. Lock-1 not yet sealed; `locked_v1/` absent.
2. **Sealed-R5 Lock-1 Build & Freeze** — execute the frozen multi-year query, v1-identical prefilter/crystallography/PoseBusters 0.3.1, full zero-leakage gates, binding-chain-anchored attribution, and one-complex-per-independent-binding-chain-cluster selection. Count `N` = independent novel binding-chain clusters under `strict_current_g4_scope` and apply the §4.1.1 3-state approval gate verbatim: `N < 100` → `BLOCKED_HARD_MIN_NOT_MET` (`lock1_sealing_allowed = false`); `100 <= N < 150` → `HARD_MIN_MET_TARGET_NOT_MET` (`lock1_sealing_allowed = false` under default `TARGET_N = 150`; sealing requires an explicit signed protocol amendment with a new `protocol_sha256`); `N >= 150` → `TARGET_MET_PENDING_OTHER_GATES` (eligible to seal only once all crystallography, PoseBusters 0.3.1, zero-leakage, binding-chain attribution, and provenance gates pass). Do **not** seal in either non-target-met state and do **not** weaken filters. Only in `TARGET_MET_PENDING_OTHER_GATES` with all other gates passing, freeze `locked_v1/` read-only, record manifest + all SHA-256s and `sealed_r5_manifest_sha256`; no evaluation yet.
3. **Cross-Leakage Gate vs Training Corpus** — after Lock-1 freeze and **before** any R4.1 training, run a bidirectional cross-leakage audit between the frozen Sealed-R5 Lock-1 and the proposed clean training corpus (P4 or selected P5 policy): PDB exact overlap = 0; ligand exact SMILES/InChIKey = 0 and ECFP4 Tanimoto `< 0.85` (report all bands/scaffold diagnostics); full-chain MMseqs2 Span B `< 0.30` + local sensitivity; gapped binding-site `< 0.40`; both directions (Lock-1 vs training and training vs Lock-1). Any overlap is fail-closed: remediate the **training corpus** (remove offending complexes) or block training; never remove/alter sealed Lock-1 entries. Record gate report SHA-256.
4. **R4.1 Clean Training** — only after gates 1–3 pass and explicit owner authorization flips the training authorization record (`STAGE2_TRAINING_AUTHORIZED = false` remains until then). Train on the approved clean corpus with deterministic seeds/checkpoint provenance recorded. No training on P4/P5 data with unresolved residual leakage or before Lock-1 freeze.
5. **Single-Shot Lock-2 Eval** — unlock `locked_v1/` once under owner-signed single-use receipt, evaluate locked pipeline vs frozen `smina --cpu 4` on the Lock-1 primary analysis set using the SAP (§7), record official results and provenance. No further evaluation runs.

### 8.2 W3 P4/P5 clean training corpus residual-leakage boundary (exact computed values)

W3's strictly read-only Stage 2.0 P4/P5 residual-leakage audit (`benchmarks/docking_search_v2/evidence/step11_stage2_w3_p4_corpus_audit.json` / `.md`, schema `betelgeuze.step11_stage2_w3_p4_corpus_audit/1.0.0`) verified:

- Baseline: **4,269** train complexes → P4 span purge removes **525** → **3,744** P4 survivors (**87.70%**). Exact PDB-ID overlap of the 3,744 P4 survivors with `CASF-85`, `PoseBusters-120`, `PB-Unseen-100`, `Sealed-R3-180`, `Sealed-R4-Drug-120` is **0** (pooled and per-cohort), and all 4,269 train vs those 5 cohorts is also **0**.
- **15 unknown-chain-role RR7 pairs** (14 `UNKNOWN_STRUCTURE_MISSING -> LIGAND_BINDING_CHAIN`, 1 reverse) are distinct from **0 unmapped train sequence hashes** (525/525 span train PDBs mapped). Their 15 unique failed structures (16 train + 1 eval `1a30`; 17 total failed/unclassified) all fail with `no_true_ligand_ccd_selected` (only solvent/buffer/metal/cofactor CCDs present, e.g. HOH/TAR/TLA/PG4/PEG/HEM/PLM; 0 missing mmCIF, 0 chain-resolution error). All **16** train PDBs involved in the 15 unknown-role pairs are already in the **525 P4-removed** set; **0** survive P4.
- **`P4_ZERO_LEAKAGE_CERTIFIED = false`** because non-span residual leakage remains on the 3,744 P4 survivors (all ligand overlap/sequence hit counts below are distinct P4-survivor train PDBs):
  - ligand exact canonical SMILES **100**, exact InChIKey **141**, ECFP4 Tanimoto `>= 0.85` **251**, `>= 0.70` **482**, exact non-empty Bemis-Murcko scaffold **1,136**, any audited ligand channel union **1,293**;
  - sequence any local hit `fident >= 0.30` **3,733**, substantive domain (`fident >= 0.30` AND `alnlen >= 50`) **1,551**, high-identity domain (`fident >= 0.50` AND `alnlen >= 50`) **87**, near-span (`fident >= 0.30` AND `max(qcov, tcov) >= 0.50`) **222**.

Exact P4 vs candidate stricter P5 purge comparison (P5a removes ligand exact/ECFP4>=0.85 vs any of 5 eval cohorts; P5b additionally removes high-identity domain `fident>=0.50, alnlen>=50`; P5c instead removes broad domain `fident>=0.30, alnlen>=50`; monotonicity `P4 >= P5a >= P5b >= P5c` verified `True`):

| Clean training policy | Removed from P4 | Survivors / 4,269 | Retention % | Unique sequences | MMseqs2 clusters | Unique ligands (canonical SMILES) | Unique ligand InChIKeys | Unique Murcko scaffolds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `P4_FULL_POLYMER_597` (current span-only) | 0 | **3,744** | **87.7020%** | 2,615 | 1,509 | 2,403 | 2,356 | 1,310 |
| `P5a_LIGAND_OVERLAP_VS_5_EVAL` | 251 | **3,493** | **81.8224%** | 2,401 | 1,396 | 2,315 | 2,292 | 1,302 |
| `P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50` | 331 | **3,413** | **79.9485%** | 2,350 | 1,375 | 2,266 | 2,243 | 1,270 |
| `P5c_LIGAND_OR_BROAD_DOMAIN_0_30_50` | 1,682 | **2,062** | **48.3017%** | 1,415 | 899 | 1,433 | 1,420 | 805 |

#### 8.2.1 P5b residual-leakage deep audit (`P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50`, 3,413 survivors)

Stage 2.0.2 requires every ligand and sequence channel in each cohort and in the pooled audit. Each pooled set must equal the union of its cohort sets. Missing evidence blocks verification. Descriptor and sequence coverage must be checked before reporting zero overlaps.

On the **3,413 P5b survivors** (331 removed from P4; 79.9485% of 4,269 train complexes; 2,350 unique sequences, 1,375 MMseqs2 clusters, 2,266 unique canonical ligand SMILES, 2,243 unique InChIKeys, 1,270 unique Murcko scaffolds), W3's Stage 2.0.1 deep audit verifies that every remaining leakage gate is **0** both pooled across the 5 evaluation cohorts and per cohort (all counts are distinct P5b-survivor train PDBs; survivor PDB-ID set SHA-256 `d09a93a10ac39877143b0bc4a7f055ae1e4185e68bd332d65262831531078617`):

| Scope | exact PDB overlap | exact canonical SMILES | exact InChIKey | ligand ECFP4>=0.85 | high-identity domain fident>=0.50 & alnlen>=50 | unknown-role train PDBs |
|---|---:|---:|---:|---:|---:|---:|
| **Pooled 5 cohorts** | 0 | 0 | 0 | 0 | 0 | 0 |
| CASF-85 | 0 | 0 | 0 | 0 | 0 | 0 |
| PoseBusters-120 | 0 | 0 | 0 | 0 | 0 | 0 |
| PB-Unseen-100 | 0 | 0 | 0 | 0 | 0 | 0 |
| Sealed-R3-180 | 0 | 0 | 0 | 0 | 0 | 0 |
| Sealed-R4-Drug-120 | 0 | 0 | 0 | 0 | 0 | 0 |

Remaining residual leakage channels that are **NOT** zero on the 3,413 P5b survivors (distinct P5b-survivor train PDBs, pooled and per cohort):

| Scope | moderate ligand ECFP4 [0.70, 0.85) | exact non-empty Bemis-Murcko scaffold | broad local domain fident [0.30, 0.50) & alnlen>=50 | near-span fident>=0.30 & max(qcov, tcov)>=0.50 | any local fident>=0.30 |
|---|---:|---:|---:|---:|---:|
| **Pooled 5 cohorts** | 229 | 942 | 1,351 | 188 | 3,405 |
| CASF-85 | 0 | 423 | 165 | 48 | 2,171 |
| PoseBusters-120 | 86 | 589 | 597 | 122 | 3,185 |
| PB-Unseen-100 | 131 | 650 | 566 | 91 | 3,099 |
| Sealed-R3-180 | 65 | 675 | 445 | 39 | 3,126 |
| Sealed-R4-Drug-120 | 17 | 246 | 379 | 107 | 2,818 |

- **`P5B_ZERO_LEAKAGE_CERTIFIED = false`** (honest): although exact PDB/SMILES/InChIKey/`ECFP4>=0.85`/high-domain `fident>=0.50, alnlen>=50`/unknown-role overlap are all verified `0` on P5b survivors, moderate ligand similarity, exact Murcko scaffold matches, broad local domain homology, and near-span/any-local sequence hits remain **and** the future Sealed-R5 Lock-1 bidirectional cross-leakage audit has not been performed. `STAGE2_TRAINING_AUTHORIZED` remains `false`, all five claim flags remain `false`, `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `locked_v1_exists = false`, `vault_sealed = false`.
- **Priority clean training candidate:** `P5b` (`3,413 / 4,269 = 79.95%`, `1,375` MMseqs2 clusters, `1,270` unique Murcko scaffolds) is the priority clean training candidate **ONLY after Sealed-R5 Lock-1 is built, frozen, and passes the bidirectional Lock-1 <-> training-corpus cross-leakage audit** (§8.1 step 3); it is not yet zero-leakage certified or authorized for training.

Per-cohort residual ligand overlap on P4 survivors (train PDB counts; exact SMILES / exact IK / ECFP4>=0.85 / ECFP4>=0.70 / exact non-empty scaffold): CASF-85 `0/0/0/0/503`; PoseBusters-120 `22/34/50/187/723`; PB-Unseen-100 `78/107/201/350/819`; Sealed-R3-180 `0/0/0/108/770`; Sealed-R4-Drug-120 `0/0/0/37/301`. Per-cohort residual local-domain sequence hits (`fident>=0.30, alnlen>=50` / high-domain `fident>=0.50, alnlen>=50` / near-span): CASF-85 `221/31/50`; PoseBusters-120 `710/29/134`; PB-Unseen-100 `660/30/108`; Sealed-R3-180 `524/14/47`; Sealed-R4-Drug-120 `439/10/116`.

**Boundary rules arising from these findings:**

- P4 alone is **not** zero-leakage certified, and similarly `P4_ZERO_LEAKAGE_CERTIFIED = false` and `P5B_ZERO_LEAKAGE_CERTIFIED = false` are reported honestly and must not be overridden by cherry-picking only exact-PDB/span checks. P4/P5 choice remains a proposal pending owner approval.
- R4.1 clean training **STILL waits until Sealed-R5 Lock-1 is built, frozen, and cross-checked against the final training corpus** via the bidirectional gate in §8.1 step 3; even the priority P5b candidate (3,413 complexes / 79.95%) and P5c (2,062 complexes / 48.30%) require that gate and explicit owner authorization. `STAGE2_TRAINING_AUTHORIZED` remains `false`, `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `locked_v1_exists = false`, `vault_sealed = false`.
- Training-corpus leakage channels are additive to the Sealed-R5 leakage exclusion universe; they can never be used to weaken Sealed-R5 filtering, and Lock-1 entries may never be modified to accommodate training data.

---

## 9. Lock-2 Single-Shot Unlock, Automatic Demotion & Determinism/Provenance

### 9.1 Lock-2 single-shot unlock rule

- `locked_v1/` is created only in the §4.1.1 `TARGET_MET_PENDING_OTHER_GATES` state (`N >= 150` independent novel binding-chain clusters under strict scope) after all crystallography, PoseBusters 0.3.1, zero-leakage, binding-chain attribution, and provenance gates pass, and is then frozen read-only (manifest + file inventory SHA-256; manifest SHA recorded in evidence and this protocol record). The other two states never permit sealing: `N < 100` is `BLOCKED_HARD_MIN_NOT_MET` (`lock1_sealing_allowed = false`), and `100 <= N < 150` is `HARD_MIN_MET_TARGET_NOT_MET` (`lock1_sealing_allowed = false` under default `TARGET_N = 150`; sealing requires an explicit signed protocol amendment with a new `protocol_sha256`). Until a valid seal, `locked_v1/` must be **absent**.
- Unlock for Lock-2 evaluation requires explicit owner approval and a signed single-use unlock receipt containing at minimum: receipt ID, owner identity/signature, approval timestamp, `protocol_sha256`, `sealed_r5_manifest_sha256`, lock directory/file inventory hash, single-use nonce, authorized evaluation command/config, and authorization scope limited to one evaluation run.
- Verification before/after evaluation: recompute SHA-256 of locked manifest and every locked file; fail closed on any mismatch or missing file. Unlock/evaluation/re-lock events are appended to an immutable audit log with timestamps and command lines.
- **Single-shot:** exactly one locked evaluation run is permitted. The run produces the official evaluation receipt and results under the pre-registered SAP.

### 9.2 Automatic demotion on repeat evaluation

- **Any** repeat evaluation of Sealed-R5 — including a second unlock, retry, re-run, partial/aborted run continuation, re-docking, re-scoring, threshold/model tuning, or evaluation of any alternative model/configuration after the first evaluation — **automatically demotes the cohort to `historical_holdout_reassessment`** and **invalidates sealed-generalization claims**.
- Demotion is recorded automatically in evidence, the receipt ledger, and benchmark documentation; claims that Sealed-R5 is an independent untouched holdout must be withdrawn. Historical reassessment results may be reported only as exploratory post-exposure analyses with all five claim flags remaining `False` and `calibrated = false`.

### 9.3 Determinism and provenance audit requirements

- **Bit-identical reproducibility:** fixed seeds (e.g., smina `--seed 7`, frozen pipeline seeds/configs), fixed thread configuration, deterministic sorted IDs, canonical JSON serialization, and checkpoint-resume verification such that a rerun on identical inputs yields bit-identical outputs (or an explicit SHA-256 diff report fails closed).
- **Provenance inventory (SHA-256 required):** this Protocol v2 document and canonical `protocol_sha256`; W1 multi-year feasibility table and selected cutoff; W2 power/MDE table; all input manifests/caches/FASTA/TSV/mmCIF provenance; pinned MMseqs2 `15-6f452` binary SHA-256 `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`; RDKit 2022.09.5, PoseBusters 0.3.1, smina binary/version, Python/OS environment; Lock-1 manifest and every locked file; unlock receipt; evaluation commands, logs, result JSON/MD; cross-leakage gate report; R4.1 checkpoint hashes and training data manifest.
- **No raw data in git:** raw coordinates/sequences/large intermediates remain in the persistent vault/work roots (e.g., `/home/betelgeuze/.betelgeuze/sealed_r5_vault/` and Stage-2 protocol work root); committed evidence JSON stays `< 2 MiB` and contains counts/SHA-256/summaries only.
- **Zero-Torch / zero-network audit guard:** Stage 1/audit evidence generation runs without Torch, network calls, GPU jobs, docking, or training; action logs must show zero forbidden runs and preserve `locked_v1/` absence until the single authorized seal.
- **Claim flags:** all five (`claim_safe`, `calibrated`, `scientifically_validated`, `scientific_validity_green`, `product_qualified`) remain `False` throughout drafting, Lock-1 build, evaluation, and historical reassessment unless a separate explicit owner-approved qualification process certifies otherwise. `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `STAGE2_TRAINING_AUTHORIZED = false`.

---

## 10. Sync & Approval Gate Tracker

| Gate / sync item | Owner | Status |
|---|---|---|
| W1 multi-year feasibility (`2025` vs `2026` split, `2021–2025` calendar vs `2021–2026` snapshot, `rho`/`P(K>=100/120/150)`) | W1 | **SYNCED** (`ae8a49ca...`) |
| W2 Stage 2.0.2 canonical `protocol_sha256` & conditional/unconditional exact McNemar MDE tables | W2 | **SYNCED** (`fd2f031a...`) |
| W3 Stage 2.0.1 P5b residual-leakage deep audit + P4/P5 & 15 unknown-role pair audit | W3 | **SYNCED** (`44cc8e19...`) |
| Owner policy decision on `>= 150` gap (pre-2021 cutoff vs `2021` `>=100` target vs `verified_g4_scope` / homomer rule) & Protocol v2 sign-off | Owner | **PENDING** |
| Sealed-R5 Lock-1 build & freeze | Authorized Stage-2 execution (not started) | **BLOCKED / NOT RUN** |
| Cross-leakage gate vs clean training corpus (`P4`/`P5b`) | Post-Lock-1 gate (not started) | **BLOCKED / NOT RUN** |
| R4.1 clean training | Not authorized (`STAGE2_TRAINING_AUTHORIZED=false`) | **BLOCKED / NOT RUN** |
| Lock-2 single-shot evaluation | Not authorized / `locked_v1/` absent | **BLOCKED / NOT RUN** |
