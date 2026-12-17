# Wave 14 Agent B — SF-1B → SF-1C product scorer 연결 검증

## 범위와 안전 선언

- 목적: 기존 SF-1B → SF-1C product bridge와 제품 scorer 인터페이스의 호환성을
  synthetic fixture 및 mock/test-double 경로로만 검증한다.
- 실제 native extension import/load/실행, 실제 분자 채점, 도킹, CASF 재로드,
  SF-1A 재준비, SF-1B 추가 실행은 **수행하지 않았다**.
- 기존 파일은 수정하지 않았다. Wave 12/13 증거, `r7_sf1b_sf1c_product_bridge.py`,
  `external_*.py`도 Agent B가 수정하지 않았다. 검증 중 MAIN이 adapter pin(63→64자),
  `serialization.py`, 공유 단위 테스트를 별도로 수정했으며, Agent B는 해당 현재
  worktree를 재검증해 보고서에 반영했다.
- 런타임 identity는 조작하지 않았다. 실제 runtime/source/Cargo lock pin이 없는
  부분은 `MissingRuntimeIdentity`로 기록했고, 테스트용 synthetic identity pin과
  분리했다.

## 검증 명령

```bash
cd /home/betelgeuze/분자동역학/.worktrees/r6
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest \
  tests/unit/test_r7_sf1b_sf1c_product_connection.py -q -p no:cacheprovider
```

결과: **6 passed, 0 failed, 0 errors**.

보고서 재생성:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tools/r7/verify_sf1c_product_connection.py \
  --output r7-evidence/r7-wave14-agent-b-product-connection/verification-report.json
```

## 검증 결과 요약

| 항목 | 결과 |
| --- | --- |
| 15-key 제품 `ExternalScoringContext` 생성 | PASS |
| `DockingProposal` 4개 + `ExternalPoseInput` 4개 + worker payload 4개 | PASS |
| `preflight_worker_request` 4/4 `valid`, worker/scorer 호출 없음 | PASS |
| bridge 결정론적 request 생성 | PASS |
| `ExternalScoringRunner` SF-0 mock 통합 | PASS |
| `build_test_double_scorer_factory` test-double seam 통합 | PASS |
| authority / pocket / scorer identity·config mismatch fail-closed | PASS |
| 현재 SF-1C 실행 준비도 | BLOCKED — MissingRuntimeIdentity + 미승인 authority |
| worker payload strict JSON 직렬화 | **PASS** — `json.dumps`/`_canonical_json`/`_reconstruct_systems` 통과 |

범위 경계: `run_approved_sf1_scoring` 전체 경로는 실행하지 않았다. 공유 synthetic
SF-1A fixture는 4개 candidate가 같은 pose를 중복하지만 SF-1 entry는 4개 candidate의
서로 다른 coordinate evidence를 요구하기 때문이다. 대신 `ExternalScoringRunner`의
SF-0 mock 통합과 `build_test_double_scorer_factory` seam을 검증했다.

### 해결된 이전 결함 (현재 상태: RESOLVED)

검증 초기에는 `build_worker_payload`가 `target.ligand_system.system.coordinates.coordinates`와
`target.receptor_system.system.coordinates.coordinates`에 live `torch.Tensor`를 그대로
담아 다음이 모두 실패했다.

- `json.dumps(request, allow_nan=False)` → `TypeError: Object of type Tensor is not JSON serializable`
- `external_real_scorer_worker._canonical_json(...)` → 동일 `TypeError`
- `external_real_scorer_worker._reconstruct_systems(target)` →
  `NativeScorerWorkerError: WORKER_TARGET_INVALID: target systems/authority cannot be reconstructed: Object of type Tensor is not JSON serializable`

MAIN이 검증 중 `betelgeuze_engine_v2/molecular/serialization.py:160-168`의
`canonical_system_document()`가 `canonical_json_value(payload)`를 반환하도록 수정했고,
그 결과 현재 bridge payload는 strict JSON으로 직렬화되며 `$tensor` canonical 문서로
복원된다.

- 현재 `json.dumps(request, allow_nan=False)` 통과
- `worker._canonical_json(...)` 통과
- `worker._reconstruct_systems(target)` 통과 (`serialization.worker_reconstruct_systems_ok=true`)
- 검증 테스트: `test_bridge_request_is_strict_json_and_worker_reconstruction_succeeds`
- 증거: `r7-evidence/r7-wave14-agent-b-product-connection/verification-report.json`의
  `prior_defect_resolution` (`current_status=RESOLVED`) 및
  `synthetic_bridge_checks.serialization`

이전 결함 이력은 수정 사실과 함께 보존하되, 현재 남은 gap으로 보고하지 않는다.

### 저장된 SF-1B reentry 경계

`r7-evidence/r7-sf1b-1gpk-001/reentry.json`은 contract
`r7-sf1b-reentry/1.0.0`, status `PREPARED_CONTEXT_ONLY`, `scorer_called=false`,
`evaluator_calls=0`인 증거 JSON이다. bridge는 `LoadedSF1ARun`과 caller가 공급하는
authority/scorer/pocket을 요구하며 reentry JSON을 직접 받지 않는다.

- `isinstance(reentry, LoadedSF1ARun)` = false
- direct bridge input accepted = false
- 필요한 caller input: `LoadedSF1ARun`, `ProductBridgeAuthority`,
  real `ScorerIdentityPin`, `ScorerV1Config`, `ScorerBackendOptions` +
  `ScorerBackendReceipt`, 승인된 `PocketDefinition`
- SF-1B reentry는 provenance로만 사용 가능하다.

### 실제 SF-1C 실행 전에 필요한 pin / approval

| ID | 상태 | 필요한 것 |
| --- | --- | --- |
| `PIN-RUNTIME-IDENTITY` | `MissingRuntimeIdentity` | 실제 `backend_version`, `rustc_version`, `target_triple`, `build_flags` 기반 NativeScorerV1 runtime identity pin |
| `PIN-NATIVE-EXTENSION` | `PRESENT_MATCH` | native `.so` SHA-256이 adapter pin과 일치 |
| `PIN-CARGO-LOCK` | `PRESENT_MATCH` | `rust_engine_v2/Cargo.lock` SHA-256이 adapter pin과 일치 |
| `PIN-SCORER-SOURCE` | `PRESENT_MATCH` | `scorer_v1.py` SHA-256이 64-hex adapter pin과 일치 (MAIN이 검증 중 63→64자로 정정, 현재 일치) |
| `PIN-SCORER-IDENTITY-ARTIFACT` | `NOT_FOUND` | 검토된 실제 `ScorerIdentityPin` + `ScorerV1Config` + `ScorerBackendOptions` + `ScorerBackendReceipt` |
| `AUTH-SF1A-SOURCE` | `EVIDENCE_PRESENT` | SF-1A approval/claim receipt (`r7-sf1a-1gpk-001`, approval sha `5e557127...59eb0`) |
| `AUTH-POCKET` | `NOT_FOUND` | caller가 승인한 `PocketDefinition` (KNOWN_POCKET, 파생 coordinate frame, receptor pocket digest 일치) |
| `AUTH-SF1C-EXECUTION` | `NOT_AUTHORIZED` | 별도 SF-1C `ScoringRunApproval` + `Sf1ExecutionApproval` |
| `AUTH-SF1C-REQUEST` | `NOT_FOUND` | loaded SF-1A target과 4개 candidate로 만든 `Sf1ScoringRequest`/selection artifact |
| `AUTH-PRODUCT-INTEGRATION` | `GAP_PRODUCT-INTEGRATION-001` | 별도 제품 통합/출시 승인과 scientific validation |

`r7-evidence/r7-sf1b-wave13-approval/approval-request.json`은 status
`PENDING_APPROVAL`이며 SF-1B reentry 전용이다. 문서에도 SF-1C는
`NOT_AUTHORIZED`로 명시되어 있으므로, 이 승인을 SF-1C 실행 승인으로 재사용할 수 없다.

### 런타임 pin 감사 메모

- `r7-evidence/r7-sf-wave4/verify_wave4.py`의 pin metadata는 synthetic 값
  (`0.0.0-synthetic`, `rustc synthetic`, `profile=synthetic`)뿐이므로 실제 runtime
  identity로 사용할 수 없다.
- 단위 테스트의 `ScorerIdentityPin`은 임시 stub 파일로 만든 synthetic test pin이며,
  real native 실행에는 사용할 수 없다.
- 검증 도중 MAIN이 `EXPECTED_SCORER_SOURCE_SHA256`의 63→64자 결함을 정정했다.
  Agent B는 기존 파일을 수정하지 않았다. 최종 보고서는 현재 worktree 기준으로
  재검증해 모순되는 63자 설명을 제거하고 64자 일치 상태를 기록했다.

## 파일

- `tools/r7/verify_sf1c_product_connection.py` — synthetic bridge 검증 + pin 감사 +
  pytest 실행 + JSON 보고서 생성 도구
- `tests/unit/test_r7_sf1b_sf1c_product_connection.py` — 6개 단위 테스트
- `r7-evidence/r7-wave14-agent-b-product-connection/verification-report.json` —
  contract matrix, mock 결과, pin 요구사항, gaps, no-native 선언, source hashes
- `r7-evidence/r7-wave14-agent-b-product-connection/FILE-SHA.tsv` — SHA-256 manifest
