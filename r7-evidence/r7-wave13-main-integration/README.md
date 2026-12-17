# R7 Wave 13 통합 보고서 (MAIN)

작성일: 2026-12-15 (Asia/Seoul)
상태: **Wave 13 개발/검증 통합 완료 — 실행 승인은 아님**
승인 상태: SF-1B 승인 패키지는 `PENDING_APPROVAL`이며, 실제 재진입/채점은 HOLD를 유지한다.

이 보고서는 Wave 12 심의의 `CORRECTION_REQUIRED` 처분에 대한 정정 결과와
Wave 13 Agent A/B/C/MAIN의 병렬 산출물을 하나로 묶은 MAIN 통합 기록이다.
실제 분자 입력 로딩, Native scorer 실행, 도킹, 최소화, 평가(evaluator) 호출은
이번 Wave에서 수행하지 않았다. 누적 evaluator 호출 수는 104회 그대로이다.

## 1. 최종 게이트

| Gate | 판정 | 근거 |
| --- | --- | --- |
| Wave 12 개발 결과 | ACCEPTED_WITH_CORRECTIONS (이력) | 심의 결과, 이번 Wave에서 지적사항 정정 |
| Wave 11 증거 복구 | ACCEPTED_WITH_CAVEAT (이력) | 과거 증거 재고정 금지 유지 |
| H geometry amendment | ACCEPTED (이력) | 기존 심의 유지 |
| Wave 13 통합 개발 | **COMPLETED** | A 계약 정정, B bridge, C 독립 QA, MAIN worker 수정 |
| SF-1B 승인 패키지 | **CORRECTION_COMPLETE / PENDING_APPROVAL** | 3개 계약 ID 정정 + 6개 라벨 3자 대조 + 변조 거절 |
| SF-1B 실제 재진입 | **HOLD** | 사용자 명시 승인 전까지 실행 금지 |
| SF-1C 실제 채점 | **NOT_AUTHORIZED** | synthetic bridge 검증만 수행 |
| R7-1C 실제 도킹 | **HOLD** | 승인 없음 |
| Production | **HOLD** | 승인 없음 |
| 누적 evaluator | **104회 유지** | Wave 13에서 evaluator 호출 0 |

## 2. Wave 12 심의 지적사항 처리

### 2.1 P0 — 승인 요청서 ↔ readiness ↔ 소스 계약 대조

| 필드 | Wave 12 승인 요청서 | 정정값 (실제 구현) | 결과 |
| --- | --- | --- | --- |
| `context_conversion` | `r7-sf1b-context-conversion/1.0.0` | `r7-sf1b-prepared-all-atom-conversion/1.0.0` | 일치 |
| `proposal_binding` | `r7-sf1b-prep-proposal-binding/1.0.0` | `r7-sf1b-candidate-proposal-binding/1.0.0` | 일치 |
| `worker_serialization_dry_run` | `r7-native-scorer-worker-request/1.0.0` | `r7-sf1b-worker-serialization-dry-run/1.0.0` | 일치 |

- 계약 상수는 `betelgeuze_engine_v2/docking/r7_sf1b_contract_registry.py`를
  단일 출처로 사용하도록 생성기와 readiness 검증기를 보정했다.
- 승인 요청서·readiness·실제 소스의 6개 라벨(`sf1b_context`,
  `context_conversion`, `proposal_binding`, `worker_serialization_dry_run`,
  `prepared_run_context`, `reentry_cli`)이 모두 일치한다.
- 3개 원 불일치 라벨과 나머지 3개 라벨을 각각 개별 변조했을 때 모두
  `CONTRACT_MISMATCH`로 거절되는 테스트를 추가했다.
- `baseline_manifest_sha256` 혼용 키는 `AMBIGUOUS_BASELINE_SHA_KEY`로 거절한다.

### 2.2 P1 — baseline SHA 명칭 분리

| 키 | 대상 파일 | 전체 SHA-256 (64 hex) |
| --- | --- | --- |
| `baseline_json_sha256` | `r7-evidence/r7-sf1b-wave13-baseline/baseline.json` | `87fc82c27a23b58eba6c484376ee5242592b05f8d9d8bbf826e35a515afb953d` |
| `baseline_file_manifest_sha256` | `r7-evidence/r7-sf1b-wave13-baseline/FILE-SHA.tsv` | `2582ac7a047c99afaf85463c5d2d8fc0e2607dfdc0b271cbaadea854ebd92bd3` |

두 해시는 각각 해당 파일과 일치하며, 승인 패키지 어디에도 모호한
`baseline_manifest_sha256` 키를 남기지 않았다.

### 2.3 PRODUCT-WORKER-BUG-001 해소

- 기존 worker는 `context.ligand_system_sha256`을 읽어
  `ExternalScoringContext`에 없는 속성 접근으로 실패할 수 있었다.
- `_validate_context_ligand_identity()`를 추가하고
  `context.ligand_topology.system_sha256`과 비교하도록 수정했다.
  위치: `betelgeuze_engine_v2/docking/external_real_scorer_worker.py:340`,
  비교문 `:350`, 호출부 `:1321`.
- `authority.ligand_system_sha256` 검사(`:678`)는 별도 안전 검사로 유지했다.
- 회귀 테스트: `tests/unit/test_r7_independent_wave7_worker.py` **45 passed**.
- 증거: `r7-evidence/r7-sf1b-wave13-worker-fix/`.

## 3. SF-1C 제품 경로 연결 — Agent B

제품 모듈 간 호환성 병목을 줄이기 위해 SF-1A 산출물을 제품
`ExternalScoringContext` / `DockingProposal` / worker 요청으로 변환하는
개발 전용 bridge를 추가했다. 실제 worker/scorer 호출은 하지 않는다.

- 구현: `betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py`
- 계약: `r7-sf1c-product-bridge/1.0.0`
- 수정 문서: `docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md`
- synthetic E2E 테스트: `tests/unit/test_r7_sf1b_sf1c_product_bridge.py` **3 passed**
  - 테스트는 실제 CASF/SF-1A 입력을 열지 않고 synthetic RDKit 분자로
    production runner를 통해 별도 synthetic SF-1A run을 만든다. 따라서
    기존 SF-1A 산출물을 재실행·재고정하지 않았다.
  - worker `_run_worker`/`score_pose`를 monkeypatch로 금지한 상태에서
    `worker_calls=0`, `scorer_calls=0`, `worker_invoked=false`,
    `scorer_called=false` 확인
  - 4개 후보에 대해 context・pose input・proposal・worker 요청・preflight 생성 확인
  - partial charge는 RDKit Gasteiger(12 iterations)로 계산하되
    `scientifically_validated=false`, `claim_safe=false`로 명시

### 3.1 11개 BLOCKER별 해결 증거

`ProductBridgeResult.blocker_evidence`가 11개 BLOCKER ID 모두에 대해
비어 있지 않은 증거를 생성하며, synthetic E2E 테스트가 이를 검증한다.

| BLOCKER ID | Wave 13 증거 요약 |
| --- | --- |
| `CTX-SCHEMA-001` | `create_external_scoring_context`로 제품 context 생성, context fingerprint·target inputs·prepared target identity 기록, SF-1B 14-key context를 worker context로 사용하지 않음 |
| `PROPOSAL-IDENTITY-001` | 후보별 제품 `DockingProposal.fingerprint_sha256`와 SF-1B proposal identity를 분리 기록, 제품/SF-1B 식별자 상이 확인 |
| `CONTRACT-CONFLICT-001` | bridge 계약과 amendment 문서 연결, `adapter_authorized=true`이지만 `execution_authorized_by_bridge=false`로 실행 승인과 분리 |
| `LIGAND-TOPOLOGY-001` | SF-1A ligand record에서 elements·bonds·formal charges·system/structure SHA를 포함한 제품 `ExternalLigandTopology` 생성 |
| `LIGAND-CHARGE-001` | 고정 Gasteiger 모델·canonical JSON digest·charge model 기록, 과학적 검증 미완료 명시 |
| `LIGAND-REFERENCE-001` | SF-1A reference record에서 `mapping_sha256`·`coordinate_frame_id`·reference hashes를 포함한 `ExternalReferenceBinding` 파생 |
| `CANDIDATE-POSE-001` | 후보별 `ExternalPoseInput` 생성, topology/charge/context fingerprint 및 ORIGINAL_POSE(score receipt 없음) 확인 |
| `CANDIDATE-INGESTION-001` | 제품 candidate ingestion/preparation adapter를 통해 후보를 `PreparedCandidateScoringInput`으로 변환 |
| `SCORER-IDENTITY-001` | 호출자가 제공한 `ScorerIdentityPin`·`ScorerV1Config`·backend options/receipt를 검증하고 임의 생성하지 않음 |
| `WORKER-REQUEST-001` | 순수 `build_worker_payload` 요청 생성 및 `preflight_worker_request`로 context/proposal/target 결합 검증 |
| `PRODUCT-WORKER-BUG-001` | 위 2.3의 worker 수정, 45개 회귀 테스트, 정적 감사에서 수정 확인 |

4개 GAP(`DOC-CONTRACT-001`, `RECEPTOR-DIGEST-001`, `CANDIDATE-SCOPE-001`,
`PRODUCT-INTEGRATION-001`)의 증거도 bridge 결과에 포함되지만, GAP은
별도 승인·실제 채점 전에는 해소된 것으로 간주하지 않는다.

## 4. 독립 QA 및 증거 손상 재발 방지 — Agent C

- 최종 판정: **PASS** (blocker 0, warning 0)
- 결과: `r7-evidence/r7-wave13-independent-qa/qa-report.json`
  - SHA-256: `c25d28a415d3b65fa67918a4dd89ffb88f00256e061837c51a6513f774eecc89`
- 해설: `r7-evidence/r7-wave13-independent-qa/NOTES.md`
  - SHA-256: `4ac3c1b993cde2de04cc2189491edf016700c6d712351246f579f8a1577230a7`
- 변경 범위: baseline 24개 중 19개 불변, 5개 변경, 49개 추가, 삭제 0,
  **unexpected 0**. 변경 5개는 모두 MAIN 소유 파일이다.
- 승인 패키지·baseline·worker-fix 매니페스트가 모두 검증되었다
  (각 6/6, 25/25, 3/3).
- W12 호환성 감사 보고서는 바이트 불변:
  `r7-evidence/r7-sf1b-sf1c-compat-w12/audit-report.json`
  - SHA-256: `4b9b3b25b5687f48879b061a5a78182b534fbd7141e3d4708b52b1ec5b46af8a`
- W12 감사는 원래 11 BLOCKER 상태를 이력으로 보존하고, 현재 소스 대상
  live 감사에서는 worker bug를 PASS로 판정한다. W12 테스트는 저장된
  보고서를 재생성하지 않고 불변 이력으로 고정한다.
- 증거 보호: 동일 바이트 재기록은 허용하되, 다른 바이트 덮어쓰기는
  `REFUSE/OVERWRITE_DIFFERENT_BYTES`로 거절하는 guard를 검증했다.
- 작업 규칙: 각 에이전트는 자기 소유 디렉터리만 쓰고, MAIN은 통합 증거
  디렉터리만 쓴다. 다른 에이전트 및 과거 Wave 증거는 읽기 전용으로 취급했다.
- 위 변경 범위는 Agent C의 QA 스냅샷 기준이다. 그 이후 MAIN은 자신의 통합
  증거 디렉터리 `r7-evidence/r7-wave13-main-integration/`에 보고서·요약·로그·
  매니페스트 4개 파일만 추가했고, 다른 파일은 변경하지 않았다.

## 5. 회귀 검증

- 진단용 전체 `tests/`는 이 작업과 무관한 Rust HIP 통합 테스트가
  하드웨어 부재로 실패하므로 사용하지 않았다.
- R7 통합 회귀 명령:
  `python3 -m pytest tests/unit/test_r7_*.py tests/integration/test_r7_*.py -q`
- 결과: **1907 passed, 1 skipped, 2 warnings in 129.87s**
- 로그: `r7-evidence/r7-wave13-main-integration/pytest-union.log`

Agent C가 별도로 실행한 표적 테스트 합계는 113 passed이다:
30 (독립 QA) + 16 (승인 계약) + 45 (worker) + 17 (W12 호환) +
3 (bridge) + 2 (worker fix audit).

## 6. 주요 파일과 해시

| 파일 | SHA-256 |
| --- | --- |
| `betelgeuze_engine_v2/docking/r7_sf1b_contract_registry.py` | `cf0b486bd6d24b63297c4902fef4ace6dd306462d4d9b86540a35c5260ea731e` |
| `betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py` | `417f6a25cb168e11a979bbc6645a274e1bc7e292cd854a53b9efa0fb06b76ff5` |
| `betelgeuze_engine_v2/docking/external_real_scorer_worker.py` | `247c076f4359cdd7b3837d5bed031d2a99a0e5e319c38d4270b78019c4a75779` |
| `tests/unit/test_r7_sf1b_sf1c_product_bridge.py` | `c7c6f268a8bf9e49ced56d864860888bb37f14cb4d1cb6ad3608b0ad46188b37` |
| `tests/unit/test_r7_wave13_approval_correction.py` | `61687357ef90ada1733b52f2a8b2a0cbb61f5838c04a87ffcd2e195b3130423e` |
| `tests/unit/test_r7_wave13_worker_fix_audit.py` | `0128ec2e0fb696b896cd9730a31c24e7c024543cfac94efecd3819bff9ffa0cb` |
| `docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md` | `490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778` |
| `r7-evidence/r7-sf1b-wave13-approval/approval-request.json` | `aa56106b153ed847e419118cc6a91008173de5573f462775ba1efec68dad8a67` |
| `r7-evidence/r7-sf1b-wave13-approval/FILE-SHA.tsv` | `6dd5e99e72c9cb6b4288276c18cfa601ef0a45b5181e1976449254a6167aa393` |
| `r7-evidence/r7-sf1b-sf1c-compat-w12/audit-report.json` | `4b9b3b25b5687f48879b061a5a78182b534fbd7141e3d4708b52b1ec5b46af8a` |

## 7. 남은 제한과 다음 승인 절차

1. **SF-1B 실제 재진입은 HOLD**다. 승인 패키지는 정정 완료 상태일 뿐,
   사용자 명시 승인을 대신하지 않는다.
2. **SF-1C 실제 채점은 NOT_AUTHORIZED**다. bridge는 synthetic 검증이며,
   `ScorerIdentityPin`/backend receipt는 호출자 제공값이다. Gasteiger
   partial charge는 과학적으로 검증되지 않았다(`scientifically_validated=false`).
3. **R7-1C 실제 도킹과 Production은 HOLD**다.
4. SF-1B 승인과 SF-1C 실행 승인은 계속 분리한다. 다음 단계에서
   사용자가 SF-1B 재진입을 승인하더라도 SF-1C 실행은 별도 승인 전까지
   수행하지 않는다.
