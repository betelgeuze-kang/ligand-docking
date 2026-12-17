# Wave 11 증거 손상 및 복구 사고 기록 (Wave 12)

작성: MAIN, 2026-12-15. 범위: 저장 증거의 무결성 사고와 복구 절차만 기술한다. 분자 계산·채점·도킹 없음. evaluator 104 유지.

## 1. 사고 요약

- 2026-12-15 19:40:10 무렵, Wave 11 산출물·증거·문서 24개 파일이 내용 `"2 2\n"`(5바이트)로 덮어써진 상태로 발견됐다.
- 대상: `r7-evidence/r7-parallel-integration-w11/*`(build_manifest.py, verify 스크립트, integration/audit JSON, FILE-SHA), `r7-evidence/independent-review/wave11-sf1a/*`, `r7-evidence/r7-sf1a-1gpk-001/*`(승인 JSON, cli-run.log, FILE-SHA 등), `r7-evidence/archive-status.json`, `r7-evidence/r7-sf1b-wave11/*`, `tools/r7/audit_sf1a_run_artifacts.py`, `tools/r7/check_sf1b_readiness.py`, `tests/unit/test_r7_independent_wave11_audit.py`, `tests/unit/test_r7_sf1b_wave11_readiness.py`, 관련 docs 3편.
- 피해 파일은 모두 파편 크기(26–3938 bytes)로 축소되었고, mtime도 19:40:10으로 바뀌었다.
- 정확한 원인은 확정하지 못했다. 당시 대화 로그상 19:40:10 전후로 별도 명령이 없었으며, 세션 상태/동시 기록과의 연관 가능성만 남겨 둔다. 동일 시각에 무관한 파일들은 영향이 없었다.
- 사고 직전(19:39) `r7-evidence/r7-sf1b-wave12-baseline/`에 W11 기준 소스·산출물 22파일 스냅샷을 떠 둔 것이 복구 기준이 됐다 (manifest SHA `e76d48e6afc923a2cd437b1cfd798a1d28bae0d686e4fc37e70d671fd21f7da4`, 22/22 PASS).

## 2. 복구 원칙

1. 저장된 정본 SHA(golden)를 기준으로 복구하고, 현재 내용을 신규 기준으로 삼지 않는다.
2. 원본 대화 로그·세션 저장소에 남은 동일 내용과 baseline 스냅샷을 출처로 사용한다.
3. 복구 후 24/24 파일 SHA가 golden과 정확히 일치하는지 독립 검증한다.
4. 원래 산출물의 의미·수치·해석은 변경하지 않는다. 파일 복구만 수행한다.
5. 사고·복구 경위는 본 문서와 `r7-evidence/r7-parallel-integration-w12/`에 기록한다.

## 3. 복구 결과

- 24개 파일 모두 내용 복구 완료. Wave 11 `FILE-SHA.tsv` 재구성 후 24/24 golden SHA 일치 (불일치 0).
- 복구된 `r7-evidence/r7-parallel-integration-w11/FILE-SHA.tsv` SHA-256: `6bbd78ff11bba29b8a50cf15f96f95b8328595c50a3de0c5a981b2fdf8e9caf3`.
- 복구된 `r7-evidence/archive-status.json` SHA-256: `eff717999d2feb63b5fbf731bb079dbcc7c85aee6a4a9d0c80e100895425ccef` (w11 CURRENT_VERIFIED, w10 HISTORICAL_SOURCE_DRIFT 유지).
- `r7-evidence/r7-parallel-integration-w11/evidence-policy-audit.json`는 원래 audit가 w11 매니페스트 드리프트로 `audit_ok=false`였음을 그대로 보존했다. 이는 사고 이전 산출물의 원 상태이며, 복구가 이를 PASS로 바꾸지 않았다.
- Wave 11 독립감사 FAIL(H geometry 당시 증거 미영속화)은 그대로 유지한다. 본 사고는 증거 파일 손상이며, FAIL 판정과 별개 사안이다.

## 4. 재발 방지와 후속 조치

- Wave 12부터 각 작업 시작 전 기준 스냅샷(`*-baseline/`)과 manifest를 먼저 보존한다.
- any evidence write는 tmp 파일 + atomic replace 또는 직접 write 전 존재 확인을 원칙으로 한다.
- 사고 재발 시 임의 재생성 대신 golden SHA 대조, baseline 출처, 복구 로그를 남긴다.
- 복구용 임시 추출 파일(`.tmp_b*.txt`)은 복구 완료 후 작업 트리에서 제거한다.
