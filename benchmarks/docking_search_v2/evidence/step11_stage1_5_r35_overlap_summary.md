# Step 11 Stage 1.5 — R3.5 Overlap Stratification, Purged Train Corpus & Unified G6 Cluster Audit (P1-01..P1-08, P2-01, P2-02 Remediated)

- **Schema:** `betelgeuze.step11_stage1_5_r35_overlap_summary/1.0.0`
- **Stage:** `STEP11_STAGE1_5_R35_OVERLAP_AND_PURGE_AUDIT`
- **PR / Remediation branch:** `feat/step11-stage1-5-official-correction` (based on `main` @ `a7ca2550f`, P1-01 cache provenance commit `3ba815fa2`)
- **Decision:** `STAGE_1_5_COMPLETE__BB_OVERLAP_NOT_DETECTED_POOLED_SUPERIORITY_NOT_ESTABLISHED__RR7_OVERLAP_196_OF_815_EVAL_PDBS__PURGED_R35_CONDITIONALLY_VIABLE_WITH_P4__UNIFIED_G6_SINGLE_POLICY_MAX_66_UNION_68_BELOW_150__NO_GO_STAGE2`
- **P1/P2 Fixes Applied:** `P1-01` (G4 mmCIF/RCSB binding-site cache provenance), `P1-02` (5-cohort Bonferroni/Holm multiplicity adjustment & exploratory framing), `P1-03` (`BB_OVERLAP_NOT_DETECTED` primary naming + `legacy_alias: BB_CLEAN` structured JSON alias + 6-field `stratum_scope_guarantees`; unstructured strings cleaned in Round 2), `P1-04` (sequence-cluster bootstrap, cluster macro-averaged, 1-rep-per-cluster metrics), `P1-05` (dynamic 15 unknown-chain-role pairs vs 0 unmapped train seq hashes; hardcoded `14` removed), `P1-06` (single-policy max 66 vs union 68 vs sealed 0; post-2025 total-exhaustion wording removed), `P1-07` (RCSB GraphQL chunk cache key & provenance bound to query/with_sequences/schema_version + force propagation + fail-closed legacy chunk rejection), `P1-08` (official JSON overclaim conclusions removed; unified 0-cohort superiority conclusion; BB and SITE 5-cohort multiplicity families recorded separately), `P2-01` (42 multi-cluster PDB exclusion sensitivity), `P2-02` (historical research-branch vs current official-correction-branch verification records separated).
- **Guards:** current `main` base `a7ca2550fa0938923e6612948308ce2a64affb82`; historical research branch basis `f4b84b921b06f3055a52f00f2e69fcf03e220ed2` recorded separately; `locked_v1/` absent; 0 new docking/GPU/training/retraining; version `v0.13.0-beta`; G4/G6 BLOCKED; `STAGE2_TRAINING_AUTHORIZED=false`; all 5 `claim_flags=false`; Zero-Torch verified.

## Worker Provenance

| Worker | Branch | Code commit | Evidence commit | P1 fixes | Tests |
|---|---|---|---|---|---:|
| w1-io-physics | `w1/step11-stage1-5-r35-raw-map` | `0a7ee28a91901ee387a52a7e00f6a2e17794f95c` | `9f547ce64ee2b37991ff805ff7a417eaf20e3769` | — | 8 passed |
| w2-api-ops | `w2/step11-stage1-5-r35-stratification` | `8b85af6348bbdc080f60363288c9d65522f46ee8` | `15725c00ba9bd030feda90a91abf9135ef562dc9` | P1-02, P1-03, P1-04, P1-08, P2-01 | 17 passed (Round 2) |
| w3-viewer-native | `w3/step11-stage1-5-train-purge-g6-union` | `b1fb9c6b0d94f26663a40ae3f38dda4284f4996e` | `1ab24092860f9a326fe54bf44b66cdc7e208c42f` | P1-05, P1-06 | 9 passed |

## 1. Raw R3.5 / smina Inventory & RR7 Join (w1)

- **Canonical per-case dataset (persistent cache only, NOT in git):** `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json` — SHA-256 `601faae8a5265ac8df66033cc14e501fa1a4618b9e70872146f97e0914d4804f`, 4,052,410 B, 900 rows; all 5 claim flags false.
- **Paired raw predictions available (5 cohorts):** CASF-85 (85), PB-120 (120), PB-Unseen-100 (100), Sealed-R3 (180; A=41/B=52/C=87), Sealed-R4-Drug (120). **Missing raw:** CASF-2016 (N=285, `RAW_PREDICTIONS_MISSING`) and LIT-PCBA per-ligand predictions (`RAW_PREDICTIONS_MISSING`) — no fabrication/interpolation/new docking.
- **Exact RR7 join (Stage 1.4 w2):** `597` span pairs = `570` B-B + `12` known non-B-B + `15` unknown-chain-role pairs (`17` failed/unclassified structures); `517` max-dir≥0.40, `459` strict-bidir≥0.40, `18` cohort-scoped ligand-similar (`13` eval PDBs; train–train/eval–eval self-matches removed in PR #654 Thread 5). **815 unique eval PDBs partition = 13 `UNKNOWN_SEPARATE` + 191 `BB_OVERLAP` + 611 `BB_OVERLAP_NOT_DETECTED`** (legacy JSON alias `BB_CLEAN`; 611 = 2 non-BB-only `6b73,7n4n` + 609 no-known-span). 5 PDBs have both B-B and unknown-side pair (`6ysp,7cl8,7kb1,7nlv,9jkz`) and remain `UNKNOWN_SEPARATE` under primary priority (sensitivity `BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE = 196/815 = 24.05%`).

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

- **Pooled superiority verdict:** Under pooled `DRUG_LIKE_SEALED_398` (N=398) and `ALL4_SEALED_485` (N=485) and multiplicity-corrected criteria, Betelgeuze statistical superiority over smina is **not demonstrated in any cohort (0 cohorts)**. On both pooled clean strata the `BB_OVERLAP_NOT_DETECTED` deltas are positive but non-significant (nominal McNemar p=0.403 / 0.374; Fisher p=0.538 / 0.549).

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

- **\*P1-02 / P1-04 / P1-08 Interpretation (`Sealed-R4-Drug`):** 개별 정확 McNemar 검정 명목상 유의(`p=0.0213`)이나 사후 층화 및 다중 비교 한계(BB 5-코호트 가족 Bonferroni/Holm `0.10635 > 0.05`)와 표적 클러스터 상관(동일가중치 macro `+9.10%p`, 95% CI `[−4.86, +23.06]%p`, 대표 1개 기준 `p=0.6875`)이 있는 **비유의한 탐색적 신호**입니다. 풀링 및 다중비교 보정 기준에서 Betelgeuze의 smina 대비 통계적 우월성은 어느 코호트에서도 입증되지 않음(0개 코호트)이며, 신규 독립 코호트에서 사전등록된 주평가 지표로 재검증이 필요합니다.
- **PB-Unseen-100:** `BB_OVERLAP_NOT_DETECTED`에서 `27/56 vs 27/56` (`0.00%p`, `p=1.000`) 및 클러스터 대표 1개 기준 `23/49 vs 23/49` (`0.00%p`, `p=1.000`)로, 독립 신규 표적 우위 주장은 공식 철회합니다.

### 2.3 Separate SITE_CLEAN_BIDIR 5-Cohort Multiplicity Family (distinct exploratory family; not combined with BB)

SITE_CLEAN_BIDIR is a **distinct exploratory test family** from the BB 5-cohort family; the two strata are never combined into a superiority claim.

| Cohort | N | Δ pp | b/c | Nominal exact McNemar p | SITE 5-Cohort Bonferroni p | SITE 5-Cohort Holm p | Reject at α=0.05 |
|---|---:|---:|---|---:|---:|---:|---|
| `CASF-85` | 73 | −5.48 | 7/11 | 0.480682 | 1.000000 | 0.961365 | False |
| `PB-120` | 69 | +10.14 | 15/8 | 0.210040 | 1.000000 | 0.674550 | False |
| `PB-Unseen-100` | 60 | +1.67 | 9/8 | 1.000000 | 1.000000 | 1.000000 | False |
| `Sealed-R3` | 170 | +4.71 | 17/9 | 0.168638 | 0.843188 | 0.674550 | False |
| `Sealed-R4-Drug` | 82 | **+12.20** | 13/3 | **0.021271** | **0.106354** | **0.106354** | False |

- SITE family significant cohort count after Bonferroni/Holm = `0` / `0`; `Sealed-R4-Drug` SITE_CLEAN_BIDIR remains only a nominal, non-significant exploratory signal after correction.
- **Unified conclusion:** 풀링(Drug-like 398, All4 485) 및 다중비교 보정 기준에서 Betelgeuze의 smina 대비 통계적 우월성은 어느 코호트에서도 입증되지 않음(0개 코호트). `Sealed-R4-Drug` `BB_OVERLAP_NOT_DETECTED` (`N=77`, `K=36` clusters)는 `+12.99%p`의 명목상 정확 McNemar `p=0.0213`을 보이나 BB 5개 코호트 가족 `Bonferroni=0.10635`, `Holm=0.10635` (>0.05)로 유의성이 유지되지 않으며, 클러스터 동일가중치(Macro) `+9.10%p 95% CI [−4.86, +23.06]%p` 및 클러스터 대표 1개 기준 `p=0.6875`로 비유의한 탐색적 신호입니다. `SITE_CLEAN_BIDIR` (`+12.20%p`, 명목 `p=0.0213`)는 BB 5-코호트 검정 집합과 별도의 탐색적 검정 범위이며, 별도 SITE 5-코호트 Bonferroni/Holm `0.10635`도 유의하지 않습니다. 두 계층을 합쳐 단정하지 않습니다.

### 2.4 Multi-Cluster PDB(42개) 제외 민감도 분석 (P2-01)

- 605개 매핑 케이스 중 다중 클러스터 귀속 42개 PDB를 제외한 단일 클러스터 귀속 케이스만 대상으로 재계산 (`seed=20261226`, `B=10000`, paired cluster bootstrap 95% CI). 제외 후 `N`, `K`, Macro/case-weighted Δpp·CI, 포함 원본 대비 Δpp 변화량·방향성 유지 여부를 `target_cluster_metrics.multi_cluster_exclusion_sensitivity`에 기록.
- **Methodological limitation:** SHA-256 사전순 대표 클러스터 선택은 결과 비의존(outcome-blind)이나 생물학적 결합 체인(binding-chain) 대표성은 미보장. **Recommendation:** `Sealed-R5 Protocol v2` 사전등록에서 결합 체인 중심(binding-chain-anchored) 클러스터 귀속 규칙을 확정할 것.

| Cohort/pool | Scope | Included N/K | Excluded multi-cluster | Single-cluster N/K | Macro Δpp [95% CI] | Case-weighted Δpp [95% CI] | Δ vs included (macro / case) | Direction maintained |
|---|---|---:|---:|---:|---|---|---|---|
| `DRUG_LIKE_SEALED_398` | `ALL_ORIGINAL` | 398/244 | 35 | 363/223 | +3.76 [−2.39, +9.88] | +5.79 [−0.58, +11.45] | −0.29 / −0.25 | True |
| `DRUG_LIKE_SEALED_398` | `BB_OVERLAP_NOT_DETECTED` | 269/168 | 29 | 240/150 | +1.67 [−6.27, +9.28] | +2.50 [−4.60, +9.20] | −0.44 / −0.47 | True |
| `ALL4_SEALED_485` | `ALL_ORIGINAL` | 485/262 | 35 | 450/241 | +3.46 [−2.17, +9.17] | +4.89 [−0.52, +10.07] | −0.29 / −0.27 | True |
| `ALL4_SEALED_485` | `BB_OVERLAP_NOT_DETECTED` | 356/186 | 29 | 327/168 | +1.46 [−5.56, +8.40] | +2.14 [−3.61, +7.75] | −0.42 / −0.39 | True |
| `CASF-85` | `BB_OVERLAP_NOT_DETECTED` | 69/30 | 9 | 60/27 | −5.19 [−18.65, +8.77] | −6.67 [−18.37, +5.26] | −0.44 / −0.87 | True |
| `PB-120` | `BB_OVERLAP_NOT_DETECTED` | 67/60 | 9 | 58/52 | +7.05 [−7.69, +21.79] | +8.62 [−5.56, +22.81] | −2.39 / −1.83 | True |
| `PB-Unseen-100` | `BB_OVERLAP_NOT_DETECTED` | 56/49 | 4 | 52/45 | +2.22 [−15.56, +20.00] | +1.92 [−12.96, +16.67] | +2.22 / +1.92 | False (baseline 0.00 → positive) |
| `Sealed-R3` | `BB_OVERLAP_NOT_DETECTED` | 164/85 | 7 | 157/80 | +2.33 [−5.38, +10.00] | +3.18 [−3.70, +10.19] | −0.98 / −0.47 | True |
| `Sealed-R4-Drug` | `BB_OVERLAP_NOT_DETECTED` | 77/36 | 6 | 71/31 | +10.56 [−5.49, +27.02] | +14.08 [+1.82, +25.68] | +1.47 / +1.10 | True |

- Direction is maintained for `DRUG_LIKE_SEALED_398`, `ALL4_SEALED_485`, and `Sealed-R4-Drug`; `PB-Unseen-100` had an original 0.00pp baseline so direction changes when single-cluster cases become slightly positive. Exclusion sensitivity does not replace primary/case-level or full cluster-unit results.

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
- **2024 Protocol v2 sensitivity (metadata/sequence-only, NOT applied):** `65` prefilter-passing novel clusters (`759` total novel 2024 clusters, corrected from buggy 197/1,852 after PR #654 Thread 4 query-FASTA fix) require net pass rates of `132.31%` (Span A: 86/65), `129.23%` (Span B: 84/65), or `126.15%` (union: 82/65) — **2024 expansion alone mathematically cannot reach 150** under the current prefilter/G4 scope.

## 5. Verification & Guards (P2-02 version separation)

Verification records are separated by branch; historical research-branch values are preserved and never mixed with the current official correction PR values.

| Verification record | Branch | Main basis | Pytest | Notes |
|---|---|---|---|---|
| **Historical Stage 1.5 research branch** | `research/step11-stage1-5-r35-overlap` | `main_at_time = f4b84b921b06f3055a52f00f2e69fcf03e220ed2` | 270 passed, 1 skipped (`tests/unit/test_step11_stage1_*.py`, historical) | `repository_hygiene_changed_count = 81`; preserved unchanged |
| **Current P1 remediation / official correction branch** | `feat/step11-stage1-5-official-correction` | `main_commit = a7ca2550fa0938923e6612948308ce2a64affb82` | 312 passed, 1 skipped (`tests/unit/test_step11_stage1_*.py`; Stage 1.5-only 34 passed; repository hygiene 46 changed PASS) | `ruff` 0 errors; Zero-Torch PASS; `locked_v1_absent=true`; `all_claim_flags_false=true` |

- Zero-Torch probe, `ruff check`, `git diff --check`, all 5 `claim_flags=false`, `locked_v1/` absent, all Stage 1.5 evidence JSONs `< 2 MiB` (`w2` JSON 2,038,712 B sha256 `3382e595e5c03a79a00e5b9934aaa2e4157d850119ecb915e8188df1a302fc9f`; `w2` MD 80,044 B sha256 `a5bc037da80febb77ee8577f0a33c13275135f8459a2869f74655c2e23c83bd9`; `w3` 373,057 B; `w1` 85,397 B; summary JSON 151,296 B).
