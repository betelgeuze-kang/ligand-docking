# R7 Wave 4 — REV7 실제 모집단 확정과 SF-1 사전등록 (MAIN)

작성: MAIN. 승인 `APPROVED_FOR_R7_1A3B_REV7_EXECUTION_01` (run `r7-1a3b-rev7-001`, 1회).
실제 분자 로드는 Agent A만 수행했다. MAIN은 저장 결과·증거만 검토했고, 코드 수정·재실행·
재채점·scoring 호출(0회)은 하지 않았다. evaluator 104회 유지.

## 1. 실행 결과

- Preflight: exit 0, `PREFLIGHT_OK` (claim 미생성), 1.76s.
- 승인 실행 1회: **exit 2 / `COMPLETED_WITH_FAILURES`**, wall 64.43s, elapsed 62.708s.
  `total_rows=370`, pass 227, ambiguous 73, failed 70, format_mismatch 0, not_run 0.
  exit 2는 예상된 결과(4ivc 73 AMBIGUOUS, 2xb8 70 FAILED)이며 재시도·백필 없음.
- 재산출 `derive_selection_rules.py --mode real`: **exit 0**, `denominator.ok=true`
  (370/370, unaccounted 0), `runner_record.ok=true`, PRIMARY 135, `mismatch.json` 없음.
- 승인 SHA 바인딩 8개 전부 일치, manifest 감사 20/20 PASS, control tests 100 passed.

## 2. 확정 모집단 (REV7, 기존 기준 그대로)

| Target | Original(번호후보) | Unique | Primary | Sensitivity | Unverified | Excluded | Failed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1gpk | 64 | 64 | 64 | 0 | 0 | 2 | 0 |
| 2xb8 | 69 | 69 | 0 | 48 | 21 | 2 | 70 |
| 3b27 | 71 | 71 | 71 | 0 | 0 | 2 | 0 |
| 3uo4 | 85 | 83 | 0 | 78 | 7 | 2 | 0 |
| 4ivc | 71 | 71 | 0 | 0 | 71 | 2 | 0 |
| **합계** | **360** | **358** | **135** | **126** | **99** | **10** | **70** |

- Unverified = `UNIQUENESS_UNVERIFIED` 28 + `COPY_EQUIVALENCE_UNVERIFIED` 71.
- Eligibility(번호후보 360): PRIMARY 135 + SENS 126 + UNVER 28 + COPY 71 = 360; alias 10 제외(total 370).
- Original은 번호후보 기준, Excluded는 reference alias(전체 10행). Failed 70은 실행 상태이며
  번호후보 자격과 겹친다: 2xb8 70행 = numbered 68 + alias 2.
- **PRIMARY 135/360 = 37.5%** (표적 단위로는 5개 중 2개: 1gpk 64, 3b27 71).
  적격률 자체를 결과로 보고하며 사후 기준 완화·재판정은 하지 않는다.

## 3. 분포와 검증값

- Graph scope: `ELEMENT_CONNECTIVITY_PRESERVING` 370/370.
- exhaustive=true 370/370. `visited == total`은 139/370 (37.57%).
  `visited` 컬럼은 **graph-automorphism을 통과한 valid mapping 뷰 수**,
  `total`은 순열 후보 수이므로 두 값의 불일치는 열거 미완성이 아니다
  (exhaustive=true는 예산 내 전수 열거 완료를 의미). 선택 규칙이 `visited==total`을
  PRIMARY 조건으로 요구해 28행(2xb8 21, 3uo4 7)이 `UNIQUENESS_UNVERIFIED`로 분류됐다.
  이 28행의 `correspondence_status`는 `UNIQUE_MAPPING`이다.
  → **기준 변경 없이 그대로 보고**하며, REV8 계약 보정 후보로만 기록한다(재실행·재판정 미승인).
- Mapping gap: 231값/139결측, median 0.215455, min 0.000134, max 1.040816 Å; <0.25 Å 126행.
- Docking RMSD(370): median 4.686794, mean 10.131871, min 0, max 53.926032 Å.
- Aligned conformer RMSD(370): median 0.794434, mean 1.005339, min 0, max 3.348038 Å.
- Pocket subset: 300/370 (81.08%) SUBSET_VERIFIED; numbered 292/360 (81.11%).
  PARTIAL 70행 전부 2xb8 (fraction 0.7467–0.9535). `pocket-parity.json`의 2xb8
  기준 리간드 fraction=0.8681(PARTIAL_SUBSET)로 알려진 표적 결손이며 산술 오류가 아니다.
- 4ivc: 73/73행 보존, numbered 71/71 `COPY_EQUIVALENCE_UNVERIFIED`, alias 2 excluded,
  전 행 status `AMBIGUOUS`, PRIMARY 0, copy 자동선택 없음.

### PRIMARY 0 표적 원인

- **2xb8**: pocket `PARTIAL_SUBSET` 실패 70행(numbered 68 + alias 2) + sensitivity 48 + unverified 21.
  유일한 PASS `2xb8_776`도 mapping gap 0.166352 Å로 sensitivity(PRIMARY 아님).
- **3uo4**: sensitivity 78(mapping gap <0.25 Å) + unverified 7, PRIMARY 0.
- **4ivc**: copy 등가성 미검증 71, PRIMARY 0.

## 4. 알려진 부수 사항

- `selection/legacy-audit.json`이 생성됐다(요청서 post-run check 9는 real population에서 남지
  않는다고 기대). 진단 전용이며 eligibility/LEGACY_DIAGNOSTIC에는 영향 없다.
  `legacy_primary_rows=221`, duplicate pair `3uo4_822/3uo4_950`.
- 3uo4 bytes 중복 2쌍(85→83 unique)은 manifest sha 기준이며 87행 모두 보존된다.

## 5. SF-1 후보 사전등록 (채점 전 고정)

- 적격 표적: 1gpk(PRIMARY 64), 3b27(PRIMARY 71).
- 표적 선택 규칙: 승인 표적 순서 `1gpk, 2xb8, 3b27, 3uo4, 4ivc`에서 PRIMARY ≥ 4인
  첫 표적 → **1gpk**. RMSD·점수·성공 여부를 사용하지 않는다.
- 후보 선택 규칙: 1gpk의 PRIMARY 행을 `file` 바이트 오름차순 정렬 후 상위 4개 →
  **1gpk_159, 1gpk_182, 1gpk_194, 1gpk_231** (고정 순서, RMSD/score 무관).
  동일 표적·동일 공통 receptor/pocket/reference/charge/scorer context에서 채점한다.
- 예산: SF-1 ≤ 4회(scorer 호출). 실제 호출은 **별도 승인 전까지 HOLD**, 현재 0회.
- 채점 전 기준: 1gpk 공통 complex PDB는 동결되어 있음
  (`.../1gpk/1gpk_complex.pdb`, sha `e4efd937…575d08`); 3b27
  (`27c68d5b…1324361`)도 PRIMARY 71로 예비 적격.

## 6. 다음 승인 요청

1. **SF-1 실제 scoring 4회** (1gpk, 위 4후보, 별도 승인).
2. **REV8 계약 보정** (`visited`/`exhaustive` 의미 정합, 2xb8 pocket 결손 처리 정책,
   3uo4 mapping side) — 실제 재실행 여부는 별도 승인.
3. R7-1C 검색 경로 착수, R8 구현은 R7 다중 표적 판정 후 별도 승인.
4. production 활성화·커밋/병합/푸시: 계속 HOLD.
