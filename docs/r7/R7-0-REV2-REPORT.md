# R7-0 REV2 — 입력 파일·실행 계약·Carrier 보정 보고

작성 2026-12-14 · 상태: **SOURCE·SYNTHETIC 완료 / 심의 요청** · 채점 0회 · 분자 역직렬화 0회

## 1. 입력 파일 목록 (370개, 개별 SHA·크기)

- 경로: `data/public_benchmarks/pdbbind_casf_pose_affinity/data_5_sdf/` (저장소 루트 기준)
- 목록: `docs/r7/R7-0-INPUT-FILES.sha256.tsv` — 370행(target, file, sha256, bytes, header8)
- 구성: 번호 후보 **360개**(1gpk 64 / 2xb8 69 / 3b27 71 / 4ivc 71 / 3uo4 85) +
  `<target>_ligand` **5개** + `<target>` **5개** = 370
- **중복 발견**: `<target>`과 `<target>_ligand`는 **바이트 동일**(5/5, cmp 확인) — 심의가
  말한 "scoring 원본"은 별도 파일이 아니라 ligand의 무확장자 별칭이다.
- **추가 중복 2쌍**(심의 지적 재확인): `3uo4_822 = 3uo4_950`, `3uo4_737 = 3uo4_831`.
- 고유 SHA **363/370**, 중복 그룹 7개(참조 별칭 5 + 번호 중복 2) —
  `docs/r7/R7-0-DUPLICATE-GROUPS.tsv`, 그룹 ID 포함 동결 매니페스트
  `docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv`(SHA `182f37cc…`).

## 1-1. 동결 분모

| 표적 | 원본 번호 후보 | 바이트 중복 제거 | 고유 SHA 그룹 |
| --- | --- | --- | --- |
| 1gpk | 64 | 64 | 64 |
| 2xb8 | 69 | 69 | 69 |
| 3b27 | 71 | 71 | 71 |
| 4ivc | 71 | 71 | 71 |
| 3uo4 | 85 | **83** | 83 |
| 합계 | **360** | **358** | 358 |

- 무결성: 전 파일 SHA256·크기 기록. 재추출 불필요(심의와 일치).

## 2. 파일 형식·로더 정적 조사 (역직렬화 없음)

- 헤더 8바이트: **370/370 `80 04`** = Python pickle **protocol 4**.
- 샘플(1gpk) 정적 바이트 스캔: `rdkit` 1, `Chem` 2, `Mol` 1회 — SDF 텍스트 마커 없음.
- 로더: `tools/accounting/build_pdbbind_casf_pose_affinity_results.py`
  - `import pickle`, `payload = pickle.loads(path.read_bytes())` (line 242)
  - docstring: *"reads local RDKit-pickled CASF ligand/reference pose pairs"*,
    *"pose-affinity adapter only"* — 도킹 검색 벤치마크가 아니라 **pose-RMSD proxy** 용도.
- 결론: 일반 SDF로 취급 금지. 역직렬화·전처리·구조 스크리닝은 별도 심의 대상(HOLD).

## 3. CASF 사용 이력·독립성 정적 감사

- `tools/product/*` 10여 개 스크립트가 CASF를 참조한다. 예:
  - `build_public_benchmark_product_preflight.py:121` — `build_pdbbind_casf_pose_affinity_results.py`를
    제품 전제조건으로 요구(archive 존재·추출·adapter 존재 blocker).
  - `build_refine_tier_public_benchmark_*` — public benchmark 준비도·지표 소스에 CASF 사용.
- 즉 CASF는 **제품 벤치마크 툴체인에서 이미 참조된 이력**이 있다. 독립 평가 자격은
  파일 무결성과 별개로 **CONDITIONAL** 판정을 유지한다(5개 표적: CONDITIONAL_PILOT).
- 독립성 확인에 필요한 추가 자료: 각 스크립트의 실제 실행 이력·출력 아티팩트(현재 미확인).

## 4. 후보 분모 정책 (확정)

- 표적별 번호 후보 64–85개 → **원본 분모(original_denominator)** 는 전체 후보 수로 보존.
- **평가 분모(evaluated_denominator)** 는 carrier 검증을 통과한 후보 수로 별도 보고.
- 점수·native RMSD 기반 사후 선별 금지. 후보 상한 초과분 삭제 금지.

## 5. Carrier 보정 (P0-1, P0-2)

| 보정 | 구현 |
| --- | --- |
| P0-1 원자 순서 결속 | `_run`이 request ligand의 원자번호(`atomic_number_for_element`)와 carrier `ligand_atomic_numbers`를 **개수·순서까지 비교**, 불일치 시 `DockingPipelineError` |
| P0-2 snapshot 불변성 | `snapshot()`/`snapshots()`가 **독립 복사본** 반환 + 반환 시점에 **coordinate fingerprint 재검증** |
| P0-2 실행 간 재사용 | `carrier.assert_unused()`를 검색 시작 전에 호출 — snapshot 또는 bind가 있으면 거절 |

- 변경: `refinement_coordinate_carrier.py` (SHA `615607e4…`), `pipeline.py` (SHA `e6ea694e…`),
  `tests/unit/test_engine_v2_r6_7_coordinate_carrier.py` **8 tests** (신규 3: 원자번호 교체 거절,
  타 실행 carrier 재사용 거절, 반환 snapshot 독립 복사).
- union **21파일 223 passed** (`r6-evidence/r6-7/regression.r7-0-rev2.log`), ruff clean.

## 5-1. 외부 후보 입력 계약 (신규)

- `betelgeuze_engine_v2/docking/external_candidate_contract.py` (SHA `1189c1e0…`)
  - `external-casf-posed-candidate/1.0.0`, `engine_search_receipt_sha256` 주입 **거절**
  - `8004` pickle proto-4 매직 강제, 바이트 검사만(`inspect_posed_pickle`)
  - 배치 denominator = 바이트 후보 수, `unique_sha_denominator` 분리 제공
- `tests/unit/test_engine_v2_r7_external_candidate_contract.py` (SHA `dd9939f6…`) **7 tests**
  (동결 매니페스트 기반 분모 360/358 검증 포함).
- 설계 문서: `docs/r7/R7-0-EXTERNAL-CANDIDATE-INPUT-CONTRACT.md`
  (검증 순서·격리 loader 조건: `python3 -I -s -S`, `unshare -n`, 2 GiB/120 s, allowlist unpickler).
- R7-1A 실행 요청서: `docs/r7/R7-1A-INPUT-VALIDATION-REQUEST.md` (정적·채점 0, 승인 대기).

## 6. 실행 계약 정정

- 정렬: **score asc → proposal_index asc → candidate_id asc** 만 사용(생산 `pipeline.py:1775`와 동일).
  **native RMSD를 동점 해소에 사용 금지**(정보 누출 방지).
- 채점 회계: R7-1A도 carrier 경로에서 엔진 authenticated search가 실행되므로 "신규 evaluator 0"이
  아니라 **엔진 내부 검색 비용 별도 계상** 단계로 명시.
- 예산: R7-1B는 원본+successor 최대 **2×후보/표적** 전제를 명시하고 별도 승인.
- 단계 분리: **R7-1A**(저장 후보 입력·기하 검증, 채점 0, 파이프라인 미호출) /
  **R7-1B**(동일 후보 보정 전후 재채점) / **R7-1C**(원본 receptor·ligand로 엔진 검색·refinement).
- 예산: R7-1B 상한 360+360=**720회**, 바이트 중복 제거 시 **716회**(추정).
- 반영 파일: `docs/r7/R7-0-EVALUATION-BUDGET.md` §1–6,
  `docs/r6/R7-0-MULTI-TARGET-VALIDATION-PLAN.md` §7·§11.

## 7. 판정 요청

| 항목 | 상태 |
| --- | --- |
| 370파일 SHA/크기 목록 | 완료 |
| 형식·로더 정적 조사 | 완료 (역직렬화 0) |
| CASF 독립성 감사 | CONDITIONAL 유지 |
| Carrier P0-1/P0-2 | 완료 + 테스트 |
| 계약 정정 | 완료 |
| 분자 역직렬화·전처리·스크리닝 | HOLD |
| R7-1A/B 실행·채점 | HOLD |

누적 NativeScorerV1 evaluator 호출: **104회 유지**(이번 라운드 0회 추가).
