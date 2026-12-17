# R7-0 EVAL 후보 목록 — 동결 초안 (읽기 전용 조사)

작성 2026-12-14 · 상태: **DRAFT_NOT_FROZEN** · 실행 미승인 · evaluator 호출 0회

## 1. 조사 범위 (읽기 전용)

- `data/public_benchmarks/pdbbind_casf_pose_affinity/` — CASF-2016 docking/scoring 아카이브,
  추출된 표적 디렉터리 **25개** (`*_complex.pdb` 1개씩), `data_5_sdf/`, affinity 매핑 파일.
- `data/public_benchmarks/lit_pcba/` — LIT-PCBA tar.xz + 라벨 CSV (docking decoy 용도).
- `data/public_benchmarks/protein_protein_docking_benchmark_v5/` — 단백질-단백질 도킹
  (소분자 R6 범위 밖, 평가 대상에서 제외).
- 6YQW·1P62: 저장소에 원본 좌표 파일이 없고 기존 진단 산출물로만 존재 → DEV로 유지.

## 2. DEV 집합 (평가 판정, 사용 금지)

| 표적 | 사용 이력 | 증거 |
| --- | --- | --- |
| 6YQW | G2-3B 진단·R6 P0/P1 반복 | `r6-evidence/`, G2-3B 보고서 |
| 1P62 | R6-4/R6-5 반복 확인 | `r6-evidence/` |

DEV는 파일럿 판정·성능 주장에 포함하지 않는다.

## 3. 후보 풀 — CASF-2016 추출 표적 25개

`1gpk 1nvq 1r5y 1s38 1syi 2cbv 2j7h 2xb8 3b27 3bgz 3dx1 3f3e 3fv1 3g0w 3n7a 3n86
3rr4 3udh 3uo4 4de1 4e5w 4ivb 4ivc 4j28 4k77`

- 현재 저장된 것은 receptor `*_complex.pdb`뿐이며, **ligand pose/topology 파일은
  아카이브(tar.xz) 내부**에 있다. 동결 전 추출·SHA 계산이 선행되어야 한다.
- 표적 선정은 구조 스크리닝(폴라 H·H-bond 병목, native-like 후보 존재) 전이다.
  스크리닝은 R7-1A 이전 별도 승인 대상이다.

### 3.1 소스 SHA (확인 완료)

| 파일 | SHA256 |
| --- | --- |
| `CASF-2016_docking.tar.xz` | `e8db14f6c3ea7971341cb2a90cd633c98c919280ace3c11dada602c44d093776` |
| `CASF-2016_scoring.tar.xz` | `03befa5b077f6bc7aa12ecb77543472929ef3031fd0dd2c26442fb13cfa6c815` |

### 3.2 pilot 후보 5개 (동결 대기, diversity 확보용 초안)

`1gpk`, `2xb8`, `3b27`, `4ivc`, `3uo4`

- 각 `*_complex.pdb` SHA는 아래와 같으며, ligand 파일 SHA는 아카이브 추출 후 추가한다.
- **선정 이유는 구조 스크리닝 결과가 아니라 "서로 다른 계열 후보"라는 실행 전 가설**이다.
- 파일럿 3–5개 결과로 일반적 성능 개선을 주장하지 않는다.

| 표적 | 파일 | SHA256 |
| --- | --- | --- |
| 1gpk | `1gpk_complex.pdb` | `e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08` |
| 2xb8 | `2xb8_complex.pdb` | `72cf49407f23d6649d7f67c505cc0a5f6ea774a059b9265a8faba331bbb8d652` |
| 3b27 | `3b27_complex.pdb` | `27c68d5b56c8dc62c91dd057b8c4bff3cb405aac35a9165caada7b1ff1324361` |
| 4ivc | `4ivc_complex.pdb` | `c1a395e4f3d53078b1ac56dd93fd09dd83db35f9a18637e05717a918e60a8d6f` |
| 3uo4 | `3uo4_complex.pdb` | (추출 전 확인 필요 — 아카이브 기준) |

## 4. 사용 이력 조사 (독립성)

`pdbbind_casf_pose_affinity` 경로는 다음 제품 도구에서 참조된다:

- `tools/accounting/build_pdbbind_casf_pose_affinity_results.py`
- `tools/product/build_refine_tier_public_benchmark_*.py`
- `tools/product/build_architecture_validation_public_benchmark_subset_manifests.py`

즉 CASF는 **제품 벤치마크(readiness/refinement tier) 계열에서 이미 사용된 이력**이 있다.
R6 docking search·joint relaxation 실험에 쓰였는지는 별도 확인이 필요하며, 현재 증거로는
"동일 데이터가 다른 목적의 벤치마크에 사용됨"까지만 확인된다.

| 표적군 | 판정 |
| --- | --- |
| 6YQW·1P62 | DEV (사용 이력 명확) |
| CASF-2016 (25개) | **CONDITIONAL** — 제품 벤치마크 이력 존재, docking-search 독립성 미확인 |
| LIT-PCBA | CONDITIONAL — decoy 평가 이력, 동일 문제 |
| 불명 표적 | 아래 §5 |

## 5. 누락·중복·이력 불명 (별도 보존)

- 6YQW·1P62 원본 구조 파일: 저장소에 없음(기존 진단 산출물만) → 재현 시 외부 입력 필요.
- CASF ligand pose: 아카이브 내부 → 동결 전 추출·SHA 필수.
- 단백질-단백질 벤치마크: 범위 밖 → 제외 목록에 기록.
- 파일럿 외 표적의 준비 상태: 미확인 → "미검증"으로 유지하고 PASS로 승격하지 않는다.

## 6. 동결 상태와 요청

- 현재: **DRAFT_NOT_FROZEN**. 파일럿 표적의 ligand 파일 SHA·전처리(수소·전하) 계약이 없으므로
  동결 불가.
- 다음 승인 시 작업:
  1. 아카이브에서 pilot 5개의 ligand 파일 추출 및 SHA 계산
  2. 입력 전처리(protonation) 계약 명시
  3. pilot 최종 목록·SHA 동결 보고서 작성
- 실행(채점·도킹)은 R7-1A/B 승인 전까지 금지한다.
