# Step 11 Stage 1.5 — R3.5 Overlap Stratification, Purged Train Corpus & Unified G6 Cluster Audit (P1-01..P1-06 Remediated)

- **Schema:** `betelgeuze.step11_stage1_5_r35_overlap_summary/1.0.0`
- **Stage:** `STEP11_STAGE1_5_R35_OVERLAP_AND_PURGE_AUDIT`
- **PR / Remediation branch:** `feat/step11-stage1-5-official-correction` (based on `main` @ `a7ca2550f`, P1-01 cache provenance commit `3ba815fa2`)
- **Decision:** `STAGE_1_5_COMPLETE__BB_OVERLAP_NOT_DETECTED_POOLED_SUPERIORITY_NOT_ESTABLISHED__RR7_OVERLAP_196_OF_815_EVAL_PDBS__PURGED_R35_CONDITIONALLY_VIABLE_WITH_P4__UNIFIED_G6_SINGLE_POLICY_MAX_66_UNION_68_BELOW_150__NO_GO_STAGE2`
- **P1 Fixes Applied:** `P1-01` (G4 mmCIF/RCSB binding-site cache provenance), `P1-02` (5-cohort Bonferroni/Holm multiplicity adjustment & exploratory framing), `P1-03` (`BB_OVERLAP_NOT_DETECTED` primary naming + `BB_CLEAN` JSON legacy alias + 6-field `stratum_scope_guarantees`), `P1-04` (sequence-cluster bootstrap, cluster macro-averaged, 1-rep-per-cluster metrics), `P1-05` (dynamic 15 unknown-chain-role pairs vs 0 unmapped train seq hashes; hardcoded `14` removed), `P1-06` (single-policy max 66 vs union 68 vs sealed 0; post-2025 total-exhaustion wording removed).
- **Guards:** `main` remains `a7ca2550f`; historical research branches untouched; `locked_v1/` absent; 0 new docking/GPU/training/retraining; version `v0.13.0-beta`; G4/G6 BLOCKED; `STAGE2_TRAINING_AUTHORIZED=false`; all 5 `claim_flags=false`; Zero-Torch verified.

## Worker Provenance

| Worker | Branch | Code commit | Evidence commit | P1 fixes | Tests |
|---|---|---|---|---|---:|
| w1-io-physics | `w1/step11-stage1-5-r35-raw-map` | `0a7ee28a91901ee387a52a7e00f6a2e17794f95c` | `9f547ce64ee2b37991ff805ff7a417eaf20e3769` | — | 8 passed |
| w2-api-ops | `w2/step11-stage1-5-r35-stratification` | `8b85af6348bbdc080f60363288c9d65522f46ee8` | `15725c00ba9bd030feda90a91abf9135ef562dc9` | P1-02, P1-03, P1-04 | 14 passed |
| w3-viewer-native | `w3/step11-stage1-5-train-purge-g6-union` | `b1fb9c6b0d94f26663a40ae3f38dda4284f4996e` | `1ab24092860f9a326fe54bf44b66cdc7e208c42f` | P1-05, P1-06 | 9 passed |

## 1. Raw R3.5 / smina Inventory & RR7 Join (w1)

- **Canonical per-case dataset (persistent cache only, NOT in git):** `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json` — SHA-256 `601faae8a5265ac8df66033cc14e501fa1a4618b9e70872146f97e0914d4804f`, 4,052,410 B, 900 rows; all 5 claim flags false.
- **Paired raw predictions available (5 cohorts):** CASF-85 (85), PB-120 (120), PB-Unseen-100 (100), Sealed-R3 (180; A=41/B=52/C=87), Sealed-R4-Drug (120). **Missing raw:** CASF-2016 (N=285, `RAW_PREDICTIONS_MISSING`) and LIT-PCBA per-ligand predictions (`RAW_PREDICTIONS_MISSING`) — no fabrication/interpolation/new docking.
- **Exact RR7 join (Stage 1.4 w2):** `597` span pairs = `570` B-B + `12` known non-B-B + `15` unknown-chain-role pairs (`17` failed/unclassified structures); `519` max-dir≥0.40, `460` strict-bidir≥0.40, `54` ligand-similar. **815 unique eval PDBs partition = 13 `UNKNOWN_SEPARATE` + 191 `BB_OVERLAP` + 611 `BB_OVERLAP_NOT_DETECTED`** (legacy JSON alias `BB_CLEAN`; 611 = 2 non-BB-only `6b73,7n4n` + 609 no-known-span). 5 PDBs have both B-B and unknown-side pair (`6ysp,7cl8,7kb1,7nlv,9jkz`) and remain `UNKNOWN_SEPARATE` under primary priority (sensitivity `BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE = 196/815 = 24.05%`).

## 2. Overlap-Stratified Performance Re-Aggregation, Multiplicity & Target-Cluster Metrics (w2)

- **Official terminology (P1-03):** `BB_OVERLAP_NOT_DETECTED` ("결합 체인 중복 미검출군"; legacy JSON alias `BB_CLEAN`). Scope guarantees: `rr7_bb_span_overlap_not_detected=true`, `unknown_cases_separated=true`; **NOT proven:** `full_protein_family_independence=false`, `full_binding_site_independence=false`, `full_chemical_scaffold_independence=false`, `model_selection_independence=false`.
- **ALL_ORIGINAL** reproduces all available sealed headline numbers exactly (Discrepancies = 0).

### 2.1 Pooled Drug-like N=398 (`DRUG_LIKE_SEALED_398`) & All-4 N=485 (`ALL4_SEALED_485`)

| Pool | Stratum | N | Betelgeuze | smina | Δ pp | Discordant (BG/SM) | Exact McNemar p |
|---|---|---:|---:|---:|---:|---:|---:|
| Drug-like 398 | `ALL_ORIGINAL` | 398 | 253 (63.57%) | 229 (57.54%) | +6.03 | 62/38 | 0.0210 |
| Drug-like 398 | `BB_OVERLAP` | 122 | 82 (67.21%) | 66 (54.10%) | +13.11 | 23/7 | 0.00522 |
| Drug-like 398 | **`BB_OVERLAP_NOT_DETECTED`** | **269** | **166 (61.71%)** | **158 (58.74%)** | **+2.97** | **39/31** | **0.403** |
| Drug-like 398 | `UNKNOWN_SEPARATE` | 7 | 5 (71.43%) | 5 (71.43%) | 0.00 | 0/0 | 1.000 |
| All4 485 | `ALL_ORIGINAL` | 485 | 273 (56.29%) | 248 (51.13%) | +5.15 | 68/43 | 0.0223 |
| All4 485 | `BB_OVERLAP` | 122 | 82 (67.21%) | 66 (54.10%) | +13.11 | 23/7 | 0.00522 |
| All4 485 | **`BB_OVERLAP_NOT_DETECTED`** | **356** | **186 (52.25%)** | **177 (49.72%)** | **+2.53** | **45/36** | **0.374** |
| All4 485 | `UNKNOWN_SEPARATE` | 7 | 5 (71.43%) | 5 (71.43%) | 0.00 | 0/0 | 1.000 |

### 2.2 Per-Cohort `BB_OVERLAP_NOT_DETECTED`, 5-Cohort Multiplicity Adjustment (P1-02) & Target-Cluster Correlation Metrics (P1-04)

MMseqs2 `15-6f452` self-clustering of 632 cached eval sequences (30%-id / 80%-span bidirectional): **335 sequence clusters** (252 singletons, max size 43; `sequence_to_cluster_sha256=96a33e30…`). Cluster paired bootstrap: `seed=20261226`, `B=10000`.

| Scope (`BB_OVERLAP_NOT_DETECTED`) | N | Clusters K | Case Δ pp | Nominal McNemar p | 5-Cohort Bonferroni / Holm p | Cluster Boot (case-wt) 95% CI | Cluster Macro Δ pp [95% CI] | 1-Rep/Cluster (BG vs SM, Δ pp, p) |
|---|---:|---:|---:|---:|---:|---|---|---|
| `DRUG_LIKE_SEALED_398` | 269 | 168 | +2.97 | 0.403 | — (pooled) | [−3.76, +9.57] | +2.12 [−5.40, +9.62] | 100/168 vs 95/168 (+2.98pp, p=0.5424) |
| `ALL4_SEALED_485` | 356 | 186 | +2.53 | 0.374 | — (pooled) | [−3.01, +7.81] | +1.88 [−4.86, +8.49] | 106/186 vs 101/186 (+2.69pp, p=0.5424) |
| `CASF-85` | 69 | 30 | −5.80 | 0.481 | 1.000 / 1.000 | [−16.44, +4.35] | −4.75 [−17.11, +7.56] | 18/30 vs 18/30 (0.00pp, p=1.0000) |
| `PB-120` | 67 | 60 | +10.45 | 0.210 | 1.000 / 0.840 | [−3.23, +23.88] | +9.44 [−5.00, +23.33] | 41/60 vs 36/60 (+8.33pp, p=0.3593) |
| `PB-Unseen-100` | 56 | 49 | 0.00 | 1.000 | 1.000 / 1.000 | [−14.29, +14.55] | 0.00 [−16.33, +16.33] | 23/49 vs 23/49 (0.00pp, p=1.0000) |
| `Sealed-R3` | 164 | 85 | +3.66 | 0.307 | 1.000 / 0.922 | [−2.90, +10.49] | +3.31 [−4.04, +10.85] | 51/85 vs 48/85 (+3.53pp, p=0.5488) |
| `Sealed-R4-Drug` | 77 | 36 | +12.99 | **0.0213*** | **0.10635 / 0.10635** | [+1.56, +23.47] | +9.10 [−4.86, +23.06] | 15/36 vs 13/36 (+5.56pp, p=0.6875) |

- **\*P1-02 / P1-04 Interpretation (`Sealed-R4-Drug`):** 개별 정확 McNemar 검정 명목상 유의(`p=0.0213`)이나 사후 층화 및 다중 비교 한계(5-코호트 Bonferroni/Holm `0.10635 > 0.05`)와 표적 클러스터 상관(macro 95% CI `[−4.86, +23.06]`, 대표 1개 기준 `p=0.6875`)이 있는 **탐색적 긍정 결과**이며, 신규 독립 코호트에서 사전등록된 주평가 지표로 재검증이 필요합니다.
- **PB-Unseen-100:** `BB_OVERLAP_NOT_DETECTED`에서 `27/56 vs 27/56` (`0.00%p`, `p=1.000`) 및 클러스터 대표 1개 기준 `23/49 vs 23/49` (`0.00%p`, `p=1.000`)로, 독립 신규 표적 우위 주장은 공식 철회합니다.

## 3. R3.5-train-4269 Purge Viability (w3 Part A — P1-05 Remediated)

- **Baseline:** 4,269 complexes / 4,269 unique PDBs / 2,932 sequence hashes / 1,603 MMseqs span clusters / 2,751 InChIKeys / 1,560 non-empty Murcko scaffolds.
- **`P4_FULL_POLYMER_597` (strictest required):** removes `525` (`12.30%`), retains **`3,744/4,269 (87.70%)`**, `2,615` seq hashes (`89.19%`), **`1,509/1,603 (94.14%)` MMseqs span clusters**, `2,356` InChIKeys (`85.64%`), `1,310` Murcko scaffolds (`83.97%`).
- **RR7 Role vs Train Mapping Separation (P1-05):**
  - Total RR7 span pairs = `597` (`570` B-B + `12` known non-B-B + `15` unknown-chain-role; dynamically verified).
  - Span-overlapping train PDBs mapped = **`525/525` (`unmapped_train_seq_hash_count = 0`)**.
  - Chain-role unresolved pairs = **`15` pairs** (`17` failed/unclassified structures) — strictly separated from train mapping completeness (`0` unmapped).
- **Verdict:** `CONDITIONAL_VIABILITY_FOR_CLEAN_R41_POSE_RANKER_RETRAINING_ONLY_WITH_P4_STRICTEST_PURGE` — corpus volume/diversity PASS, zero-leakage certification BLOCKED pending non-span leak checks & 15 unknown-role pairs, `Stage 2` retraining = `NO-GO` until `Sealed-R5 Protocol v2` is frozen.

## 4. Unified G6 Cluster Audit (w3 Part B — P1-06 Remediated)

- **Unified deduplicated PB-pass pool:** `772 + 232 (priority-313) + 10 (undownloaded-366 reps) = 1,014` unique PDBs (0 duplicates/overlaps).
- **Strict current G4 scope counts (explicitly separated):**
  - **Single-policy maximum:** **`66` independent span clusters** (`span_sensitivity_B_118`, Span B; deficit `84` vs 150)
  - **Union of all 5 evaluated policies:** **`68` independent span clusters** / `52` local (`173` clean candidates; deficit `82` / `98` vs 150) — NOT a single official protocol count
  - **Official `Sealed-R5` sealed count:** **`0`** (`G6_STATUS = BLOCKED`)
- **Authoritative verdict:** `PROTOCOL_V1_AUDITED_POOL_AND_EVALUATED_POLICIES_BELOW_150_REQUIRES_PROTOCOL_V2_OR_NEW_SOURCE` — currently audited structure pool and evaluated policies fall short of 150 (`327` of `366` undownloaded candidates remain unaudited at structure level; total post-2025 exhaustion is NOT claimed).
- **2024 Protocol v2 sensitivity (metadata/sequence-only, NOT applied):** `197` prefilter-passing novel clusters require net pass rates of `43.65%` (Span A: 86/197), `42.64%` (Span B: 84/197), or `41.62%` (union: 82/197); actual 150 attainment remains unverified.

## 5. Verification & Guards

- Combined Step 11 unit suite (`tests/unit/test_step11_stage1_*.py`): verified on `feat/step11-stage1-5-official-correction` (includes P1-01..P1-06 adversarial regression tests).
- Zero-Torch probe, `ruff check`, `git diff --check`, repository hygiene check, all 5 `claim_flags=false`, `locked_v1/` absent, all Stage 1.5 evidence JSONs `< 2 MiB` (`w2` 1,988,883 B, `w3` 373,777 B, `w1` 85,397 B, summary 79,773 B).
