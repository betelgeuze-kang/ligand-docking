# R7 SF-1B 저장 산출물 재진입 실행 증거

## 승인과 범위
- 승인 ID: `r7-sf1b-1gpk-001`
- 사용자 승인: “SF-1B 저장 산출물 재진입 1회를 승인합니다.” (2026-12-15T22:53:38+09:00)
- 동결 승인 요청서: `r7-evidence/r7-sf1b-wave13-approval/approval-request.json`
- 승인 요청서 SHA-256: `aa56106b153ed847e419118cc6a91008173de5573f462775ba1efec68dad8a67`
- 승인 요청서는 수정하지 않았으며 상태는 `PENDING_APPROVAL` 그대로 보존됨.
- 입력: SF-1A 저장 산출물 `r7-evidence/r7-sf1a-1gpk-001/sf1a-run`
- 출력: `r7-evidence/r7-sf1b-1gpk-001/reentry.json`
- 실행 횟수 1회, 재시도 0회. CASF 입력 재읽기, SF-1A 재준비, NativeScorerV1 호출, 채점, 도킹/순위화 없음.

## 실행
- 명령: `python3 tools/r7/run_sf1b_prepared_reentry.py --run-dir r7-evidence/r7-sf1a-1gpk-001/sf1a-run --out r7-evidence/r7-sf1b-1gpk-001/reentry.json --expected-target 1gpk --expected-candidates 1gpk_159,1gpk_182,1gpk_194,1gpk_231`
- 시작: `2026-12-15T22:54:40+09:00`
- 종료: `2026-12-15T22:54:43+09:00`
- 종료 코드: `0`
- 표준출력/오류: `execution.log` (0 bytes)

## 결과
- 상태: `PREPARED_CONTEXT_ONLY`
- 계약: `r7-sf1b-reentry/1.0.0` / context `r7-sf1b-prepared-context/1.1.0` / worker dry-run `r7-sf1b-worker-serialization-dry-run/1.0.0`
- 대상: `1gpk`
- 후보: `1gpk_159, 1gpk_182, 1gpk_194, 1gpk_231`
- 공통 context: **1개** (`artifact_sha256=95da1930e0582a175f0ee301ad233d63c76c1e4565d7513254a9cac71e52d3fe`)
- 후보별 proposal identity: **4개**
- 직렬화 후보 요청: `serialized_bytes=2662`, `request_sha256=f68367c5481dc175c84017e1553eef28656f9263140ae36d246d59111c24e2b9`
- `scorer_called=false`, `evaluator_calls=0`
- 누적 evaluator 104회 유지

| 후보 | proposal identity SHA-256 |
|---|---|
| `1gpk_159` | `40b5b86f9cde176b3b1a5e631e85594f2ec5ab1c01dcda9a3abfa3382aafe38e` |
| `1gpk_182` | `4c037f9abca81ee4c80fefff5f07b94d208a10ad95ef805bbcd37e8aee741740` |
| `1gpk_194` | `11515e9a83b38faa0d816b9ad14776372aa3336ca553ac3c02ea3ce35daab8ea` |
| `1gpk_231` | `c94825738bacde3c082e8571fd4c669da9710da6c98338ddab9dcf8c7ea6f92a` |

## 원본 manifest 결속
- 입력 `artifact_manifest.json` SHA-256: `2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3`
- 출력 `source_manifest_sha256`: `2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3`
- 일치: **YES**
- 승인 시점 source pin 검증: 12/12
- 실행 후 source pin 검증: 12/12
- 출력 파일: 3211 bytes, SHA-256 `ea5ffcbbfd80d858d0208006751f871911210dbd38e0953ca70d12ff11aec70d`

## 파일
- `preflight.json`: 실행 전 확인 기록
- `execution.log`: 실행 표준출력/오류 (0 bytes)
- `execution-timing.json`: 시작/종료/종료 코드
- `reentry.json`: 승인된 1회 실행 산출물
- `postcheck.json`: 실행 후 구조·결속·source pin 대조 결과
- `execution-record.json`: 승인·명령·실행 횟수·결과 기록
- `FILE-SHA.tsv`: 이 디렉터리 파일 해시 목록 (자기 자신 제외)
