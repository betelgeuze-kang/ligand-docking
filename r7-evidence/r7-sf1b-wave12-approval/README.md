# SF-1B Wave 12 실행 승인 패키지 (PENDING_APPROVAL)

이 디렉터리는 **승인 초안**이며 승인서가 아니다. 사용자 명시 승인 전에는 SF-1B 재진입을 실행하지 않는다.

## 파일

| 파일 | 내용 |
| --- | --- |
| `approval-request.json` | 승인 요청 본문 (`status=PENDING_APPROVAL`, `approval_id=r7-sf1b-1gpk-001`) |
| `source-pins.json` | W12 현재 소스 SHA와 W11 baseline SHA 대조 (변경 4파일 표시) |
| `artifact-pins.json` | SF-1A 산출물 SHA, manifest 계약·run_identity·후보 digests |
| `readiness.json` | `tools/r7/check_sf1b_readiness.py` 실행 결과 (READY, evaluator 0, payload 미열람) |
| `tools/r7/build_sf1b_wave12_package.py` | 패키지 생성 스크립트 (정적, 분자 로드 없음, 패키지 밖 도구) |
| `FILE-SHA.tsv` | 본 패키지 파일 SHA 매니페스트 |

## 요청 범위 요약

- SF-1B prepared-artifact reentry 1회, 표적 1gpk, 후보 4개(고정 순서)
- 입력은 `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/`의 저장 산출물만
- 출력은 `r7-evidence/r7-sf1b-1gpk-001/reentry.json` (이미 존재하면 거절)
- CASF 재열람 0, SF-1A 재준비 0, scorer/native 0, 최소화·도킹 0, evaluator 0 (누적 104 유지)
- SF-1B→SF-1C 호환성은 BLOCKED 판정이므로 이 승인은 SF-1C 채점을 포함하지 않는다.

상세: `docs/r7/R7-SF-1B-WAVE12-EXECUTION-CONTROL.md`.
