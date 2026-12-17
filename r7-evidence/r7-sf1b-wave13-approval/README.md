# SF-1B Wave 13 승인 패키지 (PENDING_APPROVAL)

이 디렉터리는 **승인 초안**이며 승인서가 아니다. 사용자 명시 승인 전에는
SF-1B 재진입을 실행하지 않는다. 이 패키지는 Wave 12 승인 초안을 대체하는
개정판이며, Wave 12 증거 파일은 수정하지 않았다.

## Wave 12 심의 지적사항 정정

| 필드 | Wave 12 | Wave 13 (실제 구현 계약) |
| --- | --- | --- |
| `context_conversion` | `r7-sf1b-context-conversion/1.0.0` | `r7-sf1b-prepared-all-atom-conversion/1.0.0` |
| `proposal_binding` | `r7-sf1b-prep-proposal-binding/1.0.0` | `r7-sf1b-candidate-proposal-binding/1.0.0` |
| `worker_serialization_dry_run` | `r7-native-scorer-worker-request/1.0.0` | `r7-sf1b-worker-serialization-dry-run/1.0.0` |

- 모든 계약 ID는 `betelgeuze_engine_v2/docking/r7_sf1b_contract_registry.py`의
  단일 출처에서 생성한다.
- `baseline_json_sha256`은 `baseline.json`을, `baseline_file_manifest_sha256`은
  `FILE-SHA.tsv`를 각각 가리킨다.
- `approval-request.json` ↔ `readiness.json` ↔ 실제 소스 계약의 3자 대조와
  개별 변조 거절 테스트가 추가되었다.

## 파일

| 파일 | 내용 |
| --- | --- |
| `approval-request.json` | 승인 요청 본문 (`status=PENDING_APPROVAL`, `approval_id=r7-sf1b-1gpk-001`) |
| `source-pins.json` | Wave 13 현재 실행 소스 SHA와 baseline SHA 대조, 생성기·검증기·테스트 SHA |
| `baseline-pins.json` | `baseline.json`과 `FILE-SHA.tsv`의 분리된 전체 SHA |
| `artifact-pins.json` | SF-1A 산출물 SHA, manifest 계약·run_identity·후보 digests |
| `readiness.json` | `tools/r7/check_sf1b_readiness.py` 실행 결과 |
| `FILE-SHA.tsv` | 본 패키지 파일 SHA 매니페스트 |

`tools/r7/build_sf1b_wave13_package.py`는 패키지 밖에서 이 디렉터리를
생성하며, 분자 입력을 열지 않는다.
