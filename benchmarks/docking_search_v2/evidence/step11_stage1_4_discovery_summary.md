# Step 11 Stage 1.4 — 3-Worker Research Discovery Summary (RR7 3D Closure, G4 Full CC BY 4.0, G6 Diversity 150)

- **Schema:** `betelgeuze.step11_stage1_4_discovery_summary/1.0.0`
- **Stage:** `STEP11_STAGE1_4_RESEARCH_DISCOVERY`
- **Base:** `research/step11-stage1-3-discovery` @ `98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20`
- **Integration branch:** `research/step11-stage1-4-discovery` (local-only, not merged to `main`, not pushed, no PR/tag)
- **Decision:** `STAGE_1_4_DISCOVERY_COMPLETE__RR7_BINDING_BINDING_LEAK_DOMINANT__G4_FULL_CCBY_BLOCKED__G6_CLUSTER_FIRST_BELOW_150__NO_GO_STAGE2`
- **Guards:** `main` remains `f4b84b921`; Stage 1.3 branch remains `98ab9c4bd`; PR #653 branch untouched; `locked_v1/` absent; 0 GPU/Torch/R4.1/Sealed-R5 docking-scoring-RMSD; 0 restricted-source ingestion/download; 0 protected/frozen edits; version `v0.13.0-beta`; all 5 `claim_flags=false`; all 3 resident workers alive.

## Worker Provenance (merged in order w2 -> w1 -> w3, 0 conflicts)

| Worker | Branch | Code commit | Evidence commit | Merge commit | Tests |
|---|---|---|---|---|---|
| w2-api-ops (TOP) | `w2/step11-stage1-4-rr7-581-3d` | `c5f13c3866470c39ce93fd9b6004d08a352779c5` | `0ff5558a9374ed729e9fdca844649fb2409491ce` | `fffe46b4a8a4ec61b0674cfdaf4c6c994007003b` | 5 passed |
| w1-io-physics | `w1/step11-stage1-4-g4-full-ccby` | `7f738969b4392f2d3f587c938f531fb4c2641ca6` | `6fd7f2d0d54c4488e9df8d960d60fe8c56b62c72` | `b1779372a0b242dda1715aad29647fd0eae9c1e2` | 4 passed |
| w3-viewer-native | `w3/step11-stage1-4-g6-diversity-150` | `5b26b4ce1c808ffd6cbf87f7d26b16bd04f7ecfc` | `5d8583c73d94075049838e08df2a056ed9e0eae4` | `15027a15f2efe36e9fc61dfe8f416fb755cb0715` | 6 passed |

## 1. w2 — RR7 581-Pair 3D Closure & R3.5 Historical Trust Boundary (Top Priority)

### 3D closure
- 597 span pairs involve **731 unique PDBs** (525 train / 206 eval); legacy 611 union 740 PDBs.
- 71 needed PDBs reused from local sources; **669 missing PDB mmCIFs** downloaded/cached (668 new + 1 pre-existing `14cl`), **0 failed/404/obsolete**; 125,217,318 gz bytes / 494,508,415 decompressed bytes, HTTP max 2 workers; manifest SHA-256 `fc0c9ae5…8450`; stored only under `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/rr7_mmcif/`.
- **`UNKNOWN_STRUCTURE_MISSING` reduced from 581/597 (97.3%) to 15/597 (2.51%)**: 17 valid PDBs have only buffer/solvent/ion/cofactor/no true benchmark ligand under strict selection (`1a30, 3lxm, 3rds, 4ahk, 4aoh, 4bx5, 4p7y, 4zl9, 5k30, 5m9c, 5m9m, 5m9r, 5z9j, 6xhp, 7caq, 7cas, 7ed1`), listed exactly with no guessing. 740 structures processed, 723 classified; 1,438 chain observations (1,305 contacting / 133 non-contact); 718 known benchmark ligand, 5 fallback drug-like, 13 cofactor-class flagged, 17 no true ligand. Bound-ligand selection strictly separates true ligands from EDO/SO4/GOL/CL/NA/HOH etc.

### Definitive 3×3 span matrix (rows=train B/A/U; cols=eval B/A/U; sum = 597)

| train \ eval | BINDING | AUXILIARY | UNKNOWN | total |
|---|---:|---:|---:|---:|
| **BINDING** | **570** | 8 | 1 | 579 |
| **AUXILIARY** | 2 | **2** | 0 | 4 |
| **UNKNOWN** | 14 | 0 | **0** | 14 |
| **total** | 586 | 10 | 1 | **597** |

- Symmetric: BB **570**, BA/AB **10**, BU/UB **15**, AA **2**, AU **0**, UU **0**.
- Legacy 611: B `[584,8,1]`, A `[2,2,0]`, U `[14,0,0]` (sum 611).
- Expansion: BB 570 pairs / 4,616 metadata occurrence pairs / unique PDB train 511, eval 196 / 20,963 local 3D obs pairs; BA 8/30/4/2/30; AB 2/4/1/1/4; AA 2/3/1/2/3; BU 1/2/1/1/0; UB 14/149/14/12/0.

### Day-0 gapped `qaln,taln` + true-ligand multi-modal audit (B-B pairs)
- Fresh MMseqs2 15-6f452 easy-search with same Stage 1 params + `qaln,taln` (no `qseq/tseq`): 73,041 hits / 597 span reproduced; **all rows `len(qaln)==len(taln)==alnlen` verified**; output SHA `4857cecb…63bc`; raw Stage1 m8 unchanged.
- **570/570 B-B pairs contact-auditable**; gapped contact identity max-directional ≥0.40: **519/570** (query-side PR #653-style **502**, target-side **477**); max contact identity 1.0.
- Ligand: exact InChIKey **52/570**, exact canonical SMILES **52**, ECFP4≥0.85 **54**, same/similar **54** (non-cofactor-only **53** exact IK/similar 51/53); max Tanimoto 1.0 (SBX, 1Fkh); 34 B-B pairs involve cofactor-class flagged ligands; 0 missing descriptors/contact positions.

### Per-eval-cohort leakage breakdown (full cohort; dedup union below)

| Cohort | PDBs | Seqs | Span pairs | (a) any span | (b) true B-B | (c) B-B+contact≥0.40 | (d) B-B+ligand similar | Exclusive PDB/seq |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| CASF-2016 | 285 | 171 | 72 | 72 | 66 | 61 | 0 | 200/100 |
| CASF-85 | 85 | 66 | 29 | 29 | 28 | 26 | 0 | 0/0 (subset of CASF-2016) |
| PB-120 | 120 | 129 | 176 | 176 | 164 | 155 | 28 | 120/124 |
| PB-Unseen-100 | 100 | 110 | 151 | 151 | 148 | 135 | 15 | 100/105 |
| Sealed-R3 | 180 | 123 | 47 | 47 | 47 | 37 | 0 | 180/114 |
| Sealed-R4-Drug | 120 | 105 | 146 | 146 | 145 | 131 | 10 | 120/102 |
| LIT-PCBA | 10 | 12 | 9 | 9 | 4 | 4 | 1 | 10/10 |

- Deduplicated union: **815 eval PDBs / 632 eval sequences**; (a) 597 span pairs / 206 PDBs / 185 seqs; (b) 570 / 196 / 179; (c) 519 / 187 / 175; (d) 54 / 42 / 42. Full-cohort counts double-count overlaps (e.g., CASF-85 ⊆ CASF-2016-285); evidence JSON gives full, exclusive, and union tables.
- **Verdicts:** `RR7_ROOT_CAUSE_STATUS = BINDING_BINDING_TRUE_LEAK_DOMINANT` (570/597 = 95.48% true B-B; 519/570 contact≥0.40; 54/570 ligand same/similar); `R3_5_TRUST_BOUNDARY_VERDICT = R3.5_ZERO_FULL_CHAIN_LEAKAGE_CLAIM_NOT_CERTIFIED`. No claim R3.5 is wholly invalid unless empirically proven; historical 0.299401 restricted-population reconciliation referenced only. `benchmark_card_correction_draft` and `readme_correction_draft` embedded in evidence; protected README.md/BENCHMARK_CARD.md untouched.

## 2. w1 — G4 Full BindingDB CC BY 4.0 Audit + PR #653 `qaln,taln` `71→18`

### `qaln,taln` precision dissection (exact PR #653 reproduction)
- Fresh gapped `qaln,taln` MMseqs2 on cached Stage 1 FASTAs with same options: **3,369 hits**, ALL `len(qaln)==len(taln)==alnlen`; legacy `qseq,tseq` strictly rejected (3,324/3,369 legacy rows fail length validation).
- 328 groups; binding-site identity ≥0.40 groups total **296**; historical 71 clean → **53 newly flagged** (full per-group details in evidence JSON) → **18 remaining clean**.
- Remaining 18 clean: **Tier-A Strict Kd 0 / Ki 3**; Tier-B Kd 8 / Ki 7; Stage 1.1 v2 manifest split train 2 / dev 7 / calibration 1 / independent_eval 8; Tier-A strict independent_eval Ki 3 (historical manifest slices, not reassigned).
- Stage 1.3 overbroad wording retracted (old Stage 1.3 files untouched): corrected Korean wording **`"현재 동결 기준 및 조사된 복구 시나리오에서 하한 미달"`**; English: under current frozen rules and investigated recovery scenarios only — not under any possible rule revision — N≥200 is not met.

### Full BindingDB CC BY 4.0 direct-curated archive
- Official catalog `https://www.bindingdb.org/rwd/bind/chemsearch/marvin/Download.jsp` HTTP 200; official `BindingDB_All_202612_tsv.zip` downloaded (594,896,669 B; md5 matches sidecar; SHA-256 `35d5d09c…cb86c`); no restricted archive downloaded/ingested; 9.02 GB uncompressed never extracted whole; only direct-only compact JSONL 57 MB and derived direct-only files written.
- Raw rows **3,247,008** → strict direct raw label `"Curated from the literature by BindingDB"` **93,088**; rejected **3,153,920** (ChEMBL 1,658,234; US Patent 1,351,383; PubChem 102,553; PDSP Ki 27,715; WIPO 9,953; D3R 2,990; CSAR 818; Taylor 274); 0 restricted rows retained.
- Funnel: 93,088 direct → 6,805 valid PDB ID rows → **2,628** numeric uncensored Kd/Ki endpoints (Tier-A Kd 140/Ki 884; Tier-B Kd 305/Ki 1,299) → 2,617 ligand-matched → 577 sequence-verified → 576 mmCIF-confirmed/455 PDBs (no new CIF downloads needed) → 429 contact sets across 116/123 target sequences → 16 conflict groups dropped → **328 kept groups identical to Stage 1 328** → corrected qaln/taln + leakage filters → **18 clean groups**.
- Leakage flags at cut: binding-site≥0.40 296, full-chain 218, ligand exact IK/SMILES 57/57, Tanimoto≥0.85 63, LIT exact 67/Tani 76, PDB raw 60/verified 22, missing contact set 8.
- Unified split over 18 clean groups: 9 components; train 9/dev 3/cal 0/eval 6; `verify_unified_split_independence` **pass=True, 0 violations**, 18 unique groups, digests emitted. Projected Tier-A Strict unique groups **Kd 0 / Ki 3**, independent_eval **Kd 0 / Ki 2**.
- `evaluate_g4_promotion_gate`: **BLOCKED**, failed checks `binding_site_coverage_not_verified_3d_complete`, `tier_a_eval_min_n_not_met`; binding-site coverage `PARTIAL_3D_SITE_UNVERIFIED` (116/123 contact coverage; prior 3D refs 0/5,084). Hypothetical if 3D site later verified (clearly separated/not authorized): still **BLOCKED** on `tier_a_eval_min_n_not_met` (max eval 2). N≥200 verdict **FAIL/not met**.
- Conclusion: BindingDB All_202612 is 97.1% restricted/unknown-source rows; its strict direct CC BY 4.0 subset is essentially the Stage 1 Articles dataset (+65 direct rows; same 328 dedup groups; +2 candidate endpoints 4ug2/4uhr, 1 local missing). Full direct catalog does NOT reach N≥200.

## 3. w3 — G6 Priority Cluster Diversity `>=150` Feasibility

### Undownloaded post-2025 pool (`14,146 - 2,800 = 11,346`)
- **11,346 = 366 prefilter-passing + 10,980 non-prefilter**; Stage 1 prefilter reproduced exactly (3,166 entries/3,333 ligands); metadata re-evaluation of 10,980 non-prefilter yields **0** eligible ligands. GraphQL polymer metadata fetched for all 11,346 (114 pages, 6,230,692 B, 0 missing); 14,415 sequence occurrences / 7,263 unique (366: 427/268; 10,980: 13,988/7,098).
- MMseqs2 15-6f452 full-chain span clustering: 712,353 rows / 189,095 qualifying / 100,533 unique edges; undownloaded queries 655,584 raw / 172,003 qualifying / 97,904 edges. Candidate-entry clusters **2,241**; **novel independent clusters 1,629**; reference-linked 612; novel entries 3,898; novel clusters with prefilter-366 **32** (only non-prefilter 1,597; both 16); prefilter-366 entries 41 novel / 325 reference-linked. Selected-2800 clusters 392 (183 not prior/G4-linked); prefilter-366 novel clusters absent from selected-2800: 24.
- Cluster-first representatives: all 32 eligible novel clusters covered by **39 representatives** (32 primary + 7 secondary), saving 327 downloads vs all 366 tail entries; **39/39 downloaded** (13,795,173 B, HTTP max 2, RCSB CC0); structural filter **10 pass / 29 reject** (ligand_instance_not_one 22, occupancy_not_one 7); PoseBusters 0.3.1 **10 pass / 0 reject**; PB-pass reps span **9 distinct novel clusters**.
- Leakage (10 PB-pass): PDB overlap 0, exact ligand 4, ECFP4≥0.85 4, full-chain local rejected 7/short 6/span 0/legacy 0; site default 1/short 1; global pairwise 2; LIT-PCBA full **1,565,523 rows** (0 invalid): 1 exact / 1 Tanimoto≥0.85; binding-site 3D status `PARTIAL_3D_SITE_UNVERIFIED` (308 true crystal 3D vs 4,775 fallback UNKNOWN).

| Baseline | Base clusters | Clean reps added | New clusters | Delivered clean | Delivered clusters | Deficit to 150 |
|---|---:|---:|---:|---:|---:|---:|
| Default 47 | 15 | 1 (`9PSQ`) | 1 | 48 | 16 | 134 |
| Seq-id-mode 89 | 35 | 2 (`9PSQ,9R1P`) | 2 | 91 | 37 | 113 |
| Global-pairwise 82 | 33 | 3 (`9O26,9PSQ,9R1P`) | 3 | 85 | 36 | 114 |
| Span-sensitivity-A 120 | 46 | 5 (`9MFP,9MFR,9O26,9PSQ,9R1P`) | 4 | 125 | 50 | 100 |
| Span-sensitivity-B 118 | 47 | 5 (same) | 4 | 123 | 51 | 99 |

- **Verdict:** `POST_2025_CLUSTER_FIRST_REALIZED_DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS`; best realized **51 clusters** (Span-B), deficit **99**; best clean total 125 <150 structures target (hard min 100 only exceeded via span-A sensitivity not applied).
- **2024 temporal sensitivity (metadata + sequence only, `PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY`, applied_to_stage1=false):** RCSB Search 6,426 entries (2024-01-03..2024-12-25; 0 missing entries; 11 missing a required field); 8,482 sequence occurrences / 3,958 unique (3,375 new vs 2025+prior); prefilter 1,513 entries/1,540 ligands; MMseqs2 49,285 rows / 13,911 qualifying / 12,826 edges; **2,125 2024 clusters, 1,852 novel, 197 novel clusters with prefilter-passing 2024 entries** (445 novel entries / 1,068 reference-linked). 0 2024 mmCIF downloads, no PB/leakage assertion; frozen cutoff 2025-01-01 unchanged.
- **Day-0 vs strict proposed v2:** Day-0 contract = N≥150 structures, hard min 100, 1/cluster preference; frozen status BLOCKED; post-2025 realized best clean 125 (hard min met only under span-A sensitivity; target 150 not met, clean deficit 25). Strict v2 = ≥150 independent clusters; realized best 51, exact deficit **99**; verdict `NO_GO_CURRENT_2025_CLUSTER_FIRST_POOL_BELOW_150_CLUSTERS`.
- **Roadmap:** current 2025 cluster-first pool far below 150; all 32 prefilter novel clusters already covered (upper bound even if all 32 clean ≈79 clusters based on baseline); 1,597 novel non-prefilter clusters have 0 eligible ligands and remain unsampled; 2024 metadata sensitivity shows 197 novel prefilter-passing clusters but requires owner-approved Protocol v2 + full structural/PB/leakage audit; binding-site 3D status remains `PARTIAL_3D_SITE_UNVERIFIED`; no sealing.

## 4. Integrated Go / No-Go Recommendations (Zero Spin)

| Decision | Recommendation | Basis |
|---|---|---|
| **Stage 2 training / R4.1 / Sealed-R5 eval** | **NO-GO** | G4 Tier-A Strict BLOCKED; G6 Lock-1 BLOCKED; R3.5 zero-leakage NOT certified; all claim flags False; Stage 2 not authorized. |
| **RR7 / R3.5 trust boundary** | **DO NOT CERTIFY; APPLY CORRECTION DRAFT; OWNER REMEDIATION DECISION** | 570/597 true B-B (95.48%); 519/570 contact≥0.40; 54/570 ligand same/similar; 15 unknown-side pairs from 17 no-true-ligand PDBs; per-cohort table exact; R3.5 zero-full-chain-leakage claim NOT certified. No claim R3.5 wholly invalid unless empirically proven. |
| **G4 Tier-A official promotion** | **NO-GO / BLOCKED** | Corrected qaln/taln leaves 18 clean groups; full BindingDB CC BY 4.0 direct catalog essentially same Articles dataset; Tier-A eval Kd 0/Ki 2 <200; binding-site 3D `PARTIAL_3D_SITE_UNVERIFIED`; even hypothetical verified 3D site still BLOCKED on N<200. |
| **G6 Sealed-R5 Lock-1 sealing** | **NO-GO / BLOCKED** | Frozen clean 47/89/82 <100; post-2025 cluster-first realized best 51 independent clusters vs strict 150 (deficit 99); clean best 125 <150 structures; 2024 sensitivity metadata-only (197 novel prefilter clusters) needs owner-approved Protocol v2 + full audit; `locked_v1/` absent, 0 runs. |
| **Protocol v2 (2024+ / expanded pool)** | **CONDITIONAL GO only with owner approval + full audit** | 2024 sensitivity 6,426 entries / 1,852 novel clusters / 197 novel prefilter-passing clusters metadata+sequence only; non-prefilter 1,597 clusters have 0 eligible ligands; binding-site 3D status must be resolved; strict ≥150 independent clusters still not met by current 2025 pool. |
| **Rule weakening / restricted ingestion** | **NO-GO** | No threshold/protocol weakening; ChEMBL/PubChem/Patents/PDSP/NC not ingested/downloaded; only BindingDB CC BY 4.0 direct rows retained (3,153,920 restricted rows rejected). |

## 5. Integrated Verification (`research/step11-stage1-4-discovery`)

- `python3 -m pytest -q tests/unit/test_step11_stage1_*.py`: **246 passed, 0 failed, 1 skipped** (pre-existing old `locked_v1` absence skip).
- `python3 -m ruff check benchmarks/docking_search_v2/step11_*.py tests/unit/test_step11_stage1_*.py`: **0 errors**.
- `git diff --check` clean vs base `98ab9c4bd` and `origin/main`; hygiene `--base origin/main --head HEAD`: **PASS** (changed 67).
- Zero-Torch import probe: **PASS** for all 3 new Stage 1.4 scripts.
- Protected/frozen/Stage 1.3/PR #653 diffs: **0**; `locked_v1/` absent; `main` at `f4b84b921`; Stage 1.3 branch at `98ab9c4bd`; workers alive.
- Downloads: W1 BindingDB 594,935,919 B; W2 RR7 125,217,318 gz + 494,508,415 decompressed; W3 13,795,173 B + 6,230,692 B metadata; network total ~733,948,410 B (<15 GiB); persistent cache ~1.4 GiB under `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/`; disk free 126 GiB ≥50 GiB.
- Evidence sizes <2 MiB each; all 5 claim flags false in every JSON/MD.

## 6. Residual Risks / Unknowns

1. Stage 2 / Sealed-R5 remain NO-GO; no training/R4.1/docking/scoring/RMSD/sealing; all claim flags false.
2. RR7: 15/597 unknown-side pairs remain from 17 PDBs with only buffer/solvent/cofactor/no true ligand; no guessing; R3.5 zero-full-chain-leakage claim not certified; benchmark card/README correction drafts embedded in w2 evidence (protected files untouched).
3. Per-eval-cohort counts overlap (CASF-85 subset of CASF-2016-285; sequence sharing); full, exclusive, and union counts reported; no extrapolation.
4. G4: corrected qaln/taln cut 71→18 clean; BindingDB All direct subset +65 rows vs Stage 1 Articles, same 328 dedup groups; Tier-A Strict Ki 3 / independent_eval Ki 2; binding-site 3D `PARTIAL_3D_SITE_UNVERIFIED`; Stage 1.3 wording correction recorded.
5. G6: post-2025 cluster-first best 51 clusters (deficit 99), best clean 125 vs Day-0 target 150; 1,597 non-prefilter novel clusters unsampled/0 eligible ligands; 2024 metadata-only sensitivity 1,852 novel/197 novel prefilter clusters requires owner-approved Protocol v2 + full audit.
6. Local-only integration branch not merged to `main`; no push/PR/tag; 3 resident workers alive.

## PR #654 Addendum (Thread 4 & Thread 5 P1 Recomputation)

- **Thread 4 [P1] (2024 query FASTA bug fixed):** After populating all 3,958 2024 query sequences (`0` empty; previously `3,375` empty), recomputed 2024 Protocol v2 sensitivity yields **`759` novel independent 2024 clusters** (superseding buggy `1,852`) and **`65` novel clusters with prefilter-passing 2024 entries** (`106` entries; superseding buggy `197` / `445`).
- **Thread 5 [P1] (RR7 train/eval cohort scoping fixed):** Filtering query observations to training structures and target observations to evaluation structures yields **`570` B-B pairs** (unchanged), **`517` max-dir contact ≥0.40** (was `519`), **`459` strict-bidir ≥0.40** (was `460`), and **`18` ligand same/similar pairs** (`18` exact InChIKey / `18` exact SMILES / `18` ECFP4 ≥0.85; superseding buggy `54`/`52`).
