# Sealed-R5 Lock-1 Preregistration Protocol v2 — DRAFT PROPOSAL

- **Status:** `DRAFT_PROPOSAL_PENDING_OWNER_APPROVAL`
- **Lock-1:** **NOT sealed**; `locked_v1/` **does not exist** (`locked_v1_exists = false`); `vault_sealed = false`; `sealed_r5_manifest_sha256 = null`.
- **Version:** Protocol v2 draft (`v0.13.0-beta` repo context; base commit `c4e2d263c9d88db1d0509fb85e7424ba37f46f72`, W3 branch `feat/step11-s2-w3-p4-corpus-audit-and-doc`).
- **Historical v1 record (preserved 100% untouched):** `docs/protocols/SEALED_R5_PREREGISTRATION.md` (SHA-256 `6743f3d296c278595f142af58793e60c5a512bbcb63d0c1ca84dfc7e2f95b195`, 8,275 bytes). This v2 draft does **not** modify v1 or any Stage 1.4/1.5 evidence/cache; v1 remains the frozen historical record of the `BLOCKED_HARD_MIN_NOT_MET` result.
- **Claim flags (all `False`):** `claim_safe = false`, `calibrated = false`, `scientifically_validated = false`, `scientific_validity_green = false`, `product_qualified = false`.
- **Governance status:** `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `STAGE2_TRAINING_AUTHORIZED = false`.
- **Zero-run / non-sealing guard:** no Sealed-R5 docking, rescoring, model training, model inference, RMSD evaluation, GPU job, network call, mmCIF download, Torch import, or vault seal was performed to draft this protocol. W3's read-only P4/P5 residual-leakage audit used pinned local MMseqs2 `15-6f452` (`sha256 190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`, `<= 2` threads) and local RDKit caches only; see `benchmarks/docking_search_v2/evidence/step11_stage2_w3_p4_corpus_audit.json` / `.md`.
- **Approval gate:** this document is a proposal, not a seal. Owner approval plus injection of the W1 and W2 sync blocks below is required before any Lock-1 build or training action.

---

## 1. Executive Summary and Non-Negotiable Invariants

Protocol v1 searched only entries released on or after `2025-01-01T00:00:00Z` under non-weakened structural, ligand, crystallography, PoseBusters 0.3.1, and zero-leakage filters. Its audited strict-scope clean result was **at most 66 independent span clusters (Span B single policy; 68 across the union of all five evaluated policies)**, below BOTH the hard minimum 100 and the target 150–180. Protocol v2 therefore expands the **temporal window only** (multi-year, 2022–2025) while freezing every non-temporal filter at v1 strength or stricter. No filter is weakened, no duplicate counting is allowed, and no Lock-1 seal exists until the target and hard minimum are met with an audited clean manifest.

Non-negotiable rules:

1. **No filter weakening.** Thresholds, ligand rules, crystallography rules, PoseBusters 0.3.1 pass rules, zero-leakage exclusion universe, and multiplicity-controlled analysis are identical to v1 or stricter.
2. **Temporal expansion only.** The candidate query date window is the only protocol degree of freedom relaxed in v2; it is frozen once by owner-approved W1 feasibility evidence and never tuned after outcomes.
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

### 2.2 Recomputed 2024 temporal sensitivity proves temporal expansion beyond 2024 is mathematically required

The PR #654 Thread 4 recomputation (after fixing the 2024 query FASTA empty-sequence bug) of the metadata/sequence-only 2024 sensitivity produced:

| 2024 sensitivity quantity (metadata + sequence only, NOT applied) | Exact value |
|---|---:|
| 2024 entries matching date window | 6,426 |
| 2024 prefilter-passing entries / ligands | 1,513 / 1,540 |
| 2024 raw sequence occurrences / unique sequences | 8,482 / 3,958 (3,375 new vs 2025+prior) |
| Novel independent 2024 clusters (total) | 759 |
| Novel 2024 clusters with prefilter-passing entries (**strict upper bound on new clean clusters**) | **65** (106 entries) |

Even under the impossible optimistic assumption that **all 65** prefilter-passing 2024 candidates pass every structural, crystallography, PoseBusters 0.3.1, and zero-leakage filter and yield 65 distinct novel clean clusters:

- Span B maximum: **66 + 65 = 131 < 150**;
- five-policy union: **68 + 65 = 133 < 150**;
- required net pass rates from 2024 candidates alone: Span A `86/65 = 132.31%`, Span B `84/65 = 129.23%`, union `82/65 = 126.15%` — all **>100%**, i.e., mathematically impossible.

The 65 candidates are metadata/sequence-level only (0 mmCIF downloads, no PoseBusters or leakage audit); the true achievable count is lower still. Therefore **temporal expansion beyond 2024 is mathematically required without weakening filters** (or a new authorized source/protocol). Protocol v2 provides that expansion by a pre-registered multi-year window, not by threshold relaxation.

---

## 3. Frozen Non-Weakened Structural, Ligand, Crystallography & PoseBusters 0.3.1 Invariants

Every v1 invariant below is carried into v2 **100% identical** (or stricter where explicitly noted). Any proposed change to a non-temporal invariant requires a new owner-approved preregistration and invalidates this draft; it cannot be slipped into a temporal expansion.

| # | Domain | Frozen v1 rule | Protocol v2 rule | Relation |
|---:|---|---|---|---|
| 1 | RCSB query endpoint | RCSB Search API v2 `https://search.rcsb.org/rcsbsearch/v2/query` | Identical | identical |
| 2 | Experimental method | `exptl.method == "X-RAY DIFFRACTION"` | Identical | identical |
| 3 | Resolution | `rcsb_entry_info.resolution_combined <= 2.5` Å | Identical | identical |
| 4 | Non-polymer presence | `rcsb_entry_info.nonpolymer_entity_count >= 1` | Identical | identical |
| 5 | Temporal cutoff | `rcsb_accession_info.initial_release_date >= 2025-01-01T00:00:00Z` | Multi-year window `initial_release_date >= selected_cutoff` (see §4; selected cutoff `[TBD_SYNC_FROM_W1]`) | **only temporal relaxation** |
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

Protocol v2 replaces the single-year v1 cutoff with a **pre-registered multi-year temporal window** spanning 2022–2025:

- The candidate query window is defined by a single frozen lower bound `selected_cutoff` on `rcsb_accession_info.initial_release_date` and an inclusive upper bound at the protocol freeze date (no future entries; no per-outcome year cherry-picking). The window is **selected once** before any Lock-1 build, based only on outcome-blind W1 metadata/sequence cluster feasibility, and is recorded verbatim in the Lock-1 manifest and vault provenance.
- All candidates inside the declared window are processed by the identical v1 non-temporal filters (Table §3). Years are **not** silently skipped or selectively re-downloaded after seeing leakage/PoseBusters outcomes; any re-query requires a new preregistration and new protocol hash.
- The selected cutoff must be one of the pre-declared candidate cutoffs evaluated in W1's feasibility table (e.g., `2022-01-01T00:00:00Z`, `2023-01-01T00:00:00Z`, `2024-01-01T00:00:00Z`, or `2025-01-01T00:00:00Z` as reference), and must project **>= 150 independent binding-chain clusters** under the governing `strict_current_g4_scope` with all v1 filters unweakened and the binding-chain-anchored attribution rule (§6). A projection that reaches 150 only under the non-governing `verified_g4_scope`, or only by weakening any filter or counting reference-linked clusters as novel, is **NOT acceptable**.
- If no evaluated cutoff projects >=150 clean independent binding-chain clusters under strict scope, **Lock-1 remains BLOCKED**; Protocol v2 does not authorize a weakened fallback.
- Feasibility projections are metadata/sequence-level upper bounds only; the actual count is determined only by the full Lock-1 pipeline (prefilter → download → crystallography → PoseBusters 0.3.1 → zero-leakage → attribution → one-per-cluster selection). Hard minimum 100 is necessary but **not sufficient**: the preregistered target is >=150; failure to reach the target is reported honestly as BLOCKED rather than lowering the target.

### 4.2 W1 feasibility sync block (coordinator integration required)

<!-- BEGIN TBD_SYNC_FROM_W1 -->
> **[TBD_SYNC_FROM_W1: multi-year 2022-2025 cluster feasibility table and selected cutoff]**
>
> Coordinator must inject W1's exact, SHA-256-bound multi-year feasibility table here before owner approval / Lock-1 build:
>
> | Metric (strict_current_g4_scope unless noted) | 2022 | 2023 | 2024 (recomputed anchor: 65 novel prefilter-passing clusters / 759 novel total) | 2025 (v1 anchor: 14,146 entries / 3,166 prefilter / 66 Span B / 68 union) | Cumulative 2022–2025 selected window |
> |---|---|---:|---:|---:|---:|---:|
> | RCSB entries matching query | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` | 6,426 (recorded anchor) | 14,146 (recorded anchor) | `[TBD_SYNC_FROM_W1]` |
> | Prefilter-passing entries / ligands | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` | 1,513 / 1,540 (recorded anchor) | 3,166 / 3,333 (recorded anchor) | `[TBD_SYNC_FROM_W1]` |
> | Unique new sequences vs prior universe | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` | 3,375 new / 3,958 total | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` |
> | Novel independent span clusters (total) | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` | 759 (recorded anchor) | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` |
> | Novel clusters with prefilter-passing entries (upper bound) | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` | 65 (recorded anchor) | 66 Span B / 68 union (audited anchors) | `[TBD_SYNC_FROM_W1]` |
> | Verified_g4_scope sensitivity (NOT governing) | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` | `[TBD_SYNC_FROM_W1]` |
> | **Selected cutoff** | — | — | — | — | **`[TBD_SYNC_FROM_W1: selected_cutoff]`** |
>
> W1 must also provide: query JSON SHA-256, per-year metadata cache SHA-256, MMseqs2 `15-6f452` binary SHA-256, search command/flags, cluster graph construction rule (Span B full-chain + attribution), and explicit statement of whether each year's `strict_current_g4_scope` count can reach >=150 without weakening any filter. Until this block is injected and owner-approved, `selected_cutoff = TBD` and Lock-1 cannot be built or sealed.
<!-- END TBD_SYNC_FROM_W1 -->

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

- If coordinates, ligand heavy atoms, chain IDs, or a contacting chain's sequence are missing/unresolvable, or if `C` is empty, the attribution is **`UNKNOWN`** and the candidate is **fail-closed excluded** from Lock-1 clean manifest (never silently assigned or defaulted to a chain).
- For each chain `c in C`, compute:
  1. `contact_residue_count(c)` = number of distinct polymer residues in `c` with any non-hydrogen heavy atom `<= 5.0 Å` from any ligand heavy atom;
  2. `contact_atom_pair_count(c)` = number of `(chain heavy atom, ligand heavy atom)` pairs with distance `<= 5.0 Å`.
- **Tie-break order (strict, deterministic, outcome-blind):** (i) maximize `contact_residue_count`; (ii) maximize `contact_atom_pair_count`; (iii) lexicographically smallest `auth_asym_id` (chain ID); (iv) lexicographically smallest `label_asym_id`; (v) lexicographically smallest chain sequence SHA-256. The selected chain `c*` uniquely determines the candidate's attribution.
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

- Secondary endpoints are analyzed only as a pre-declared **secondary family**, never substituted for the primary endpoint, and multiplicity-controlled with **Holm-Bonferroni step-down** at `alpha = 0.05` across the declared family `m = 4`:
  1. Top-3 `PB-Valid & RMSD <= 2.0 Å`;
  2. Top-5 `PB-Valid & RMSD <= 2.0 Å`;
  3. Top-1 `PB-Valid` (pose validity rate);
  4. Top-1 `RMSD <= 2.0 Å` (without PB gate).
- Each secondary uses the same exact two-sided McNemar pairing against frozen smina; Holm-Bonferroni adjusted p-values are computed in deterministic sorted order (ties broken lexicographically by endpoint ID). Any additional exploratory stratum (e.g., `BB_OVERLAP_NOT_DETECTED` vs `BB_OVERLAP`, affinity/ranking) is a **distinct exploratory family** with its own explicit `m` and multiplicity statement, never pooled into the primary or secondary claim. Affinity/ranking claims, if any, may use only assay-type-separated Kd or Ki (never pooled, no surrogate fallback), remain exploratory, and all claim flags remain `False` unless separately qualified.
- No alpha spending, no optional stopping, no interim peeking on Sealed-R5; the evaluation is single-shot.

### 7.3 W2 power/MDE and protocol hash sync block (coordinator integration required)

<!-- BEGIN TBD_SYNC_FROM_W2 -->
> **[TBD_SYNC_FROM_W2: protocol_sha256 and McNemar power/MDE table]**
>
> Coordinator must inject W2's exact, canonical `protocol_sha256` and precomputed McNemar power / minimum-detectable-effect (MDE) table here before owner approval:
>
> - `protocol_sha256 = [TBD_SYNC_FROM_W2]` (SHA-256 of canonical frozen Protocol v2 JSON payload; recorded verbatim in the Lock-1 manifest and signed unlock receipt; any change invalidates preregistration).
> - `mcnemar_power_mde_table`: exact two-sided McNemar power/MDE table at `alpha = 0.05`, power `0.80` and `0.90`, across candidate `N = K` analysis-unit sizes (1 complex per independent binding-chain cluster) and prespecified discordant-pair rate scenarios, reporting minimum detectable success-rate difference (`delta_pp`) and minimum discordant counts `(b, c)`.
> - `design_assumptions`: paired binary outcomes on the Lock-1 one-complex-per-cluster set; no multiplicity adjustment on primary; Holm-Bonferroni `m=4` secondary family; all failures counted as failures.
> - `W2_power_table_sha256 = [TBD_SYNC_FROM_W2]`.
>
> Until W2 injects these values, `protocol_sha256` is absent and Lock-1 cannot be sealed or frozen.
<!-- END TBD_SYNC_FROM_W2 -->

---

## 8. Strict Execution Order & P4/P5 Clean Training Corpus Boundary

### 8.1 Mandatory ordered gates (no gate may be skipped or reordered)

1. **Protocol v2 Approval** — W1/W2 sync blocks filled with exact SHA-256-bound values; `protocol_sha256` recorded; owner signs off this draft (`DRAFT_PROPOSAL_PENDING_OWNER_APPROVAL` -> approved); v1 remains untouched. Lock-1 not yet sealed; `locked_v1/` absent.
2. **Sealed-R5 Lock-1 Build & Freeze** — execute the frozen multi-year query, v1-identical prefilter/crystallography/PoseBusters 0.3.1, full zero-leakage gates, binding-chain-anchored attribution, and one-complex-per-independent-binding-chain-cluster selection. Verify `N >= 150` independent novel binding-chain clusters under `strict_current_g4_scope` (hard min 100; target 150). If not met, report `BLOCKED_HARD_MIN_NOT_MET`, do **not** seal, do **not** weaken filters. If met, freeze `locked_v1/` read-only, record manifest + all SHA-256s and `sealed_r5_manifest_sha256`; no evaluation yet.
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

Per-cohort residual ligand overlap on P4 survivors (train PDB counts; exact SMILES / exact IK / ECFP4>=0.85 / ECFP4>=0.70 / exact non-empty scaffold): CASF-85 `0/0/0/0/503`; PoseBusters-120 `22/34/50/187/723`; PB-Unseen-100 `78/107/201/350/819`; Sealed-R3-180 `0/0/0/108/770`; Sealed-R4-Drug-120 `0/0/0/37/301`. Per-cohort residual local-domain sequence hits (`fident>=0.30, alnlen>=50` / high-domain `fident>=0.50, alnlen>=50` / near-span): CASF-85 `221/31/50`; PoseBusters-120 `710/29/134`; PB-Unseen-100 `660/30/108`; Sealed-R3-180 `524/14/47`; Sealed-R4-Drug-120 `439/10/116`.

**Boundary rules arising from these findings:**

- P4 alone is **not** zero-leakage certified; P4/P5 choice remains a proposal pending owner approval. `P4_ZERO_LEAKAGE_CERTIFIED = false` is reported honestly and must not be overridden by cherry-picking only exact-PDB/span checks.
- R4.1 clean training **STILL waits until Sealed-R5 Lock-1 is built, frozen, and cross-checked against the final training corpus** via the bidirectional gate in §8.1 step 3; even P5c (which retains 2,062 complexes / 48.30%) requires that gate and explicit owner authorization. `STAGE2_TRAINING_AUTHORIZED` remains `false`, `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `locked_v1_exists = false`, `vault_sealed = false`.
- Training-corpus leakage channels are additive to the Sealed-R5 leakage exclusion universe; they can never be used to weaken Sealed-R5 filtering, and Lock-1 entries may never be modified to accommodate training data.

---

## 9. Lock-2 Single-Shot Unlock, Automatic Demotion & Determinism/Provenance

### 9.1 Lock-2 single-shot unlock rule

- `locked_v1/` is created only after Lock-1 build passes (N >= 150 under strict scope and all gates) and is frozen read-only (manifest + file inventory SHA-256; manifest SHA recorded in evidence and this protocol record). Until then `locked_v1/` must be **absent**.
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

## 10. Open Sync Items (Blocking Approval)

| Sync item | Owner | Status |
|---|---|---|
| `[TBD_SYNC_FROM_W1: multi-year 2022-2025 cluster feasibility table and selected cutoff]` | W1 | **PENDING** |
| `[TBD_SYNC_FROM_W2: protocol_sha256 and McNemar power/MDE table]` | W2 | **PENDING** |
| Owner approval of Protocol v2 draft | Owner | **PENDING** |
| Sealed-R5 Lock-1 build & freeze | Authorized Stage-2 execution (not started) | **BLOCKED / NOT RUN** |
| Cross-leakage gate vs training corpus | Post-Lock-1 gate (not started) | **BLOCKED / NOT RUN** |
| R4.1 clean training | Not authorized (`STAGE2_TRAINING_AUTHORIZED=false`) | **BLOCKED / NOT RUN** |
| Lock-2 single-shot evaluation | Not authorized / `locked_v1/` absent | **BLOCKED / NOT RUN** |
