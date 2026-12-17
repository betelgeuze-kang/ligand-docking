# R7 SF-1A Wave 11 실행 보고 — 승인서 정정 및 1gpk 실제 준비 1회

상태: **EXECUTED_APPROVED_SINGLE_RUN** · 실행일 2026-12-15 (KST)
승인: `CONDITIONALLY_APPROVED_FOR_R7_SF1A_PREPARATION_01`

## 1. 승인서 사전 정정

- `docs/r7/R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md`의 stale runner SHA
  `a81e4c7d…` 2곳(§4 표, §6 JSON 예시)을 실제 SHA
  `1ae64a9fad136575450b77589f009a2fd503367943bb0ee6efbed991cdc0e840`로 정정했다.
- §8의 "SF-1A→SF-1B 필드 누락" 문장을 Wave 9 당시 과거 상태로 명시했다.
- 정정 후 승인서 문서 SHA: `c4b7a12d93998be88632415b189c7d854cbcbac120e407516798f0fa2d0a3d1b`.
- `tools/r7/freeze_sf1a_wave10_pins.py --json-out r7-evidence/r7-parallel-integration-w10/approval-pins.json`
  재실행: `complete=true`, `missing_files=[]`, runner pin `1ae64a9f…` 확인.
- 실행 소스는 변경하지 않았다. Runner/Loader/Provider/Artifact store/Molecule
  serialization/Preparation worker/CLI/Reference mapping artifact 8개 pin은
  리뷰 기재값과 전부 일치함을 재대조했다.
  - 기록: `r7-evidence/r7-sf1a-1gpk-001/approval-correction-check.json`
- Wave 10 통합 증거는 보존했고, 문서 정정에 따라 w10 manifest/policy audit만
  재검증했다(19/19 PASS, `audit_ok=true`).

## 2. 승인 artifact

- Run ID / approval_id: `r7-sf1a-1gpk-001`
- path: `r7-evidence/r7-sf1a-1gpk-001/approval.json`
- 승인 파일 SHA-256: `5e557127cfa40c5fda6b42eae56a93d3e76a766e53758e415261282a8c859eb0`
- status `APPROVED`, nonce 단일 사용(claim 소비 완료), issued/expires timezone 포함,
  claim path는 승인 파일과 결속.
- `approval_message_id`: `wave10-review-2026-12-15T18:18:23+09:00-APPROVED_FOR_R7_SF1A_PREPARATION_01`

## 3. 실행 결과 (1회, Agent A 단독)

- CLI: `tools/r7/run_sf1a_preparation.py` (감독 프로세스, `--synthetic-qa` 미사용)
- exit code 0, `status=COMPLETED`, wall 1.309 s (한도 300 s)
- `RLIMIT_AS=4 GiB` 적용 기록, `observed_memory_kind=peak_rss`,
  peak RSS 136,941,568 bytes (별도 지표)
- 후보 4/4 COMPLETED, failed 0, not_run 0
  - 1gpk_159 / 1gpk_182 / 1gpk_194 / 1gpk_231
  - 각 37 atoms = 18 heavy + 19 H, C15H19N2O, formal charge +1
  - 원자 순서 및 H-parent map 보존, explicit H 19 유지, 자동 H 재생성 0
  - 원본 좌표와 prepared 좌표 bit-identical (각 후보 coordinate SHA 동일)
  - H geometry 전부 PASS (H 결합 거리 1.0299–1.1001 Å)
- 공통 receptor: `receptor_coordinates_sha256=feece6a5…`,
  `receptor_system_sha256=fea26ee0…`, 후보 전체 동일, receptor_reference와
  max abs diff 0.0 Å
- reference: 좌표 변위 0.0 Å, `reference_coordinates_sha256=76e9be5e…`,
  `reference_mapping_sha256=5ccb0142…`
- `preparation_binding_sha256=a5d633bb068857ac2610354c7db7a016362b971b70e9314ea769891b2bdfe238`
- `result_sha256=002eb62cade0e4c306464223f09942c79665c6d321337f4275a2a93a1e9e16e6`
- `artifact_manifest.json`: `complete=true`, artifacts 28, required 4/4
- `failure_ledger.json`: failures `[]`
- evaluator: before/after 104/104, `scorer_called=false`, `scorer_status=BLOCKED`
- 산출물: `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/` (receptor/, reference/,
  ligands/<candidate>/, artifact_manifest.json, result.json, claim_receipt.json,
  failure_ledger.json, approval.json)
- 로그: `r7-evidence/r7-sf1a-1gpk-001/cli-run.log`

## 4. 독립 QA 감사 (Agent C, 저장 산출물만)

- 도구 `tools/r7/audit_sf1a_run_artifacts.py`, 합성 변조 테스트 21 passed, ruff PASS.
- 산출물 감사: `r7-evidence/independent-review/wave11-sf1a/audit.json`
  - manifest complete=true, 28/28 artifact files SHA/크기 검증
  - 4/4 candidates: 37/18/19, C15H19N2O, +1, 원자 순서/H-parent, 독립 H geometry 재계산
    위반 0건 (최대 결합 길이 편차 0.02006 Å, 최소 H···H 1.564 Å)
  - evaluator 104→104, `scorer_called=false`, SF-1B/SF-1C 0/0
  - 결과 status **FAIL(exit code 3)** — 계약 기준 실패가 아니라 감사 도구가 요구한
    "저장된 hydrogen-geometry 상태" 증거가 SF-1A record/result에 영속화되지 않은 것
    (`HYDROGEN_GEOMETRY_EVIDENCE_MISSING`, 4 후보) 때문이다. warning:
    `SF1BC_NO_EXPLICIT_COUNTERS`(명시적 sf1b/sf1c 카운터 필드 부재).
- 해석: 준비 계약의 "H geometry 게이트 통과"는 실행 중 강제되어 통과했고, 독립 재계산도
  위반 0건이지만, 감사 증거로 남기려면 후속 코드 Wave에서 저장 레코드에 H geometry
  보고서/상태를 영속화해야 한다. **제품 코드 변경·재실행은 이번 승인 범위 밖이라
  수행하지 않았다.**

## 5. 상태와 다음 단계

- SF-1A 실제 준비: **완료(1회, 승인 범위 내)**
- SF-1B 공통 context 실행: **PENDING_APPROVAL / HOLD** — 요청서
  `docs/r7/R7-SF-1B-EXECUTION-REQUEST.md` (Wave 11 REV) 준비됨
- SF-1C native scoring(4회): HOLD
- production 기본 경로/가중치/토크나이저/러너 불변
- evaluator 누적 104회 유지
