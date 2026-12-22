# Phase 3 공통 계약 초안 — run request/receipt lifecycle

상태: **설계 초안**. 이 문서는 Phase 3의 제품 기능을 구현하거나 실행 경로를
추가하지 않는다. Phase 2.2에서 확인한 현재 wire 계약과 semantic 검증 경계를
정리하고, Phase 3에서 결정해야 할 항목과 아직 **UNKNOWN**인 항목을 분리한다.

## 1. 범위와 기존 계약과의 관계

현재 wire 계약은 변경하지 않는다.

| 계층 | 현재 소유자 | 버전/형태 | Phase 2.2 결정 |
| --- | --- | --- | --- |
| `RunRequest` | `betelgeuze_app/contracts.py` | `betelgeuze.run_request/1.0.0` | 구조 검증 유지 |
| `RunReceipt` | `betelgeuze_app/contracts.py` | `betelgeuze.run_receipt/1.0.0` | 구조 검증 유지 |
| JSON schema | `docs/refactoring/contracts/*.schema.json` | Draft 2020-12, `1.0.0` | 이번 라운드에서 수정하지 않음 |
| semantic receipt profile | `betelgeuze_app/receipt_contract.py` | `betelgeuze.run_receipt.semantics/1.0.0` | 새 검증 계층 |

`betelgeuze_app.receipt_contract.validate_run_receipt(receipt, *,
allow_unknown_status=False)`는 `RunReceipt` 또는 그 JSON mapping을 받아
구조 검증을 먼저 통과시킨 뒤 의미 검증을 수행한다. 구조 검증의 오류 메시지는
`RunReceipt.from_dict`의 기존 동작을 보존하며, 새 계층은
`ReceiptContractError(ValueError)`로 감싼다. 반환값은 검증된
`RunReceipt` 인스턴스다.

기존 `RunReceipt`의 public API, schema_version, golden 직렬화는 바꾸지 않는다.
따라서 wire schema 1.0.0이 허용하는 비어 있지 않은 미래 status는 구조
계약에서는 계속 통과한다. 새 semantic profile은 기본적으로 알려진 terminal
status만 허용하고, 미래/역사적 소유자 정의 status는
`allow_unknown_status=True`로 명시한 경우에만 허용한다. 이는 기존 계약을
깨는 변경이 아니라 **검증 강도를 선택할 수 있는 additive 계층**이다.

## 2. Run lifecycle

Phase 3의 목표 lifecycle은 다음과 같이 제안하지만, 현재 `RunRequest`에는
상태 필드가 없고 persistence/job API도 없다.

```text
requested -> accepted -> running -> terminal
                                   ├─ succeeded
                                   ├─ failed
                                   ├─ cancelled
                                   └─ blocked
```

- `RunRequest`는 실행 전 요청(payload)이며 상태를 포함하지 않는다.
- `RunReceipt`는 완료된 실행의 terminal 기록이다. 따라서 `pending`,
  `queued`, `running`은 receipt status로 허용하지 않는다.
- `blocked`는 정책·의존성·준비 상태 때문에 실행이 완료되지 않은 terminal
  결과다. 자동 재시도 여부는 이 계약이 결정하지 않는다.
- 실행 전 상태와 running 상태의 저장 위치, 전이 주체, 재시작 복구는
  **UNKNOWN**이다.

## 3. Status와 error

### 3.1 Semantic profile의 terminal status

| status | 의미 | error | artifact |
| --- | --- | --- | --- |
| `succeeded` | 요청된 작업이 성공적으로 완료됨 | 반드시 `null` | 0개 이상 |
| `failed` | 실행 오류로 종료됨 | 필수, 비어 있지 않은 mapping | 0개 이상, 부분 artifact 허용 |
| `cancelled` | 사용자/운영 취소로 종료됨 | 필수, 비어 있지 않은 mapping | 0개 이상, 부분 artifact 허용 |
| `blocked` | 정책/준비/의존성 등으로 완료하지 못함 | 선택: null 허용, 있으면 비어 있지 않은 mapping | 0개 이상, 부분 artifact 허용 |

status는 정확히 위 소문자 문자열 중 하나여야 한다. 대소문자 변환, 별칭,
자동 보정은 하지 않는다. `pending`/`queued`/`running`처럼 의미가 확정된
비종료 상태는 compatibility mode에서도 `non_terminal_status`로 거부한다.
알 수 없는 미래/역사적 status는 기본적으로 `unknown_status`로 거부하고,
`allow_unknown_status=True`인 compatibility mode에서만 통과한다. 이 모드는
미래 status의 분류를 소유자에게 위임하며 status-error 결합을 해석하지 않는다.

### 3.2 Error object

현재 schema는 `error`를 `null` 또는 object로만 제한하고 내부 필드는 소유자
정의로 둔다. Phase 2.2 semantic profile도 다음 최소 규칙만 강제한다.

- `failed`/`cancelled` receipt의 `error`는 필수이며 비어 있지 않은 mapping이어야
  한다. `blocked`는 기존 wire 계약과의 하위 호환을 위해 `error: null`을
  허용하지만, error가 있으면 비어 있지 않은 mapping이어야 한다.
- `error.code`가 존재하면 비어 있지 않은 문자열이어야 한다.
- `code`, `message`, `details`, `retryable`의 전체 taxonomy와 필수 조합은
  아직 소유자별로 다를 수 있으므로 이번 라운드에서 강제하지 않는다.

Phase 3 후보 taxonomy(권고이며 현재 validator가 강제하지 않음):

| 후보 code | 의미 |
| --- | --- |
| `invalid_request` | 요청 계약 위반 |
| `permission_denied` | 권한/opt-in 경계 위반 |
| `dependency_unavailable` | 필요한 CLI/패키지/자원 부재 |
| `not_enabled` | 기능이 비활성/차단됨 |
| `execution_failed` | 실행 중 오류 |
| `cancelled_by_operator` | 운영자 취소 |
| `contract_violation` | 결과/영수증 계약 불일치 |

`message`는 사람용 설명, `details`는 소유자 정의 구조, `retryable`은
재시도 가능성 힌트로 제안한다. 세 필드의 필수 여부와 정확한 타입은
**UNKNOWN**이며 Phase 3 소유자 합의가 필요하다.

## 4. 시간 계약

- `started_at`과 `finished_at`은 timezone-aware ISO-8601 timestamp여야 한다.
- `Z`/`z` UTC 표기와 명시적 offset(`+09:00`, `-05:00`)을 허용한다.
- naive timestamp(offset 없음), date-only 값, 파싱 불가 값은 거부한다.
- `finished_at >= started_at`을 요구한다. 두 값이 같으면 허용한다.
- 서로 다른 offset의 timestamp는 UTC instant로 비교한다.
- 어느 시계를 권위로 삼는지, clock skew 허용치, 미래 timestamp 거부 여부,
  실행 전/후 monotonic 보장은 **UNKNOWN**이다.

## 5. Artifact 정합성

기존 구조 계약을 유지하면서 semantic profile은 다음을 추가한다.

- artifact는 mapping이고 `path`는 비어 있지 않은 문자열, `sha256`은 64자
  소문자 hexadecimal, 선택적 `size`는 boolean이 아닌 음이 아닌 정수다.
- artifact의 추가 key(`media_type` 등)는 보존한다.
- **정확히 같은 `path` 문자열의 중복은 금지**한다. 현재 버전은 path를
  normalize하지 않으므로 `./a`와 `a`, 대소문자 차이, symlink/alias는 서로
  다른 문자열로 취급된다. 정규화/동일 파일 판정은 **UNKNOWN**이다.
- `failed`/`cancelled`/`blocked` receipt는 부분 artifact를 가질 수 있다.
  이 경우 artifact 목록은 완전한 결과 집합이 아니다. 현재 계약에는
  "partial" marker나 완전성 필드가 없으므로 소비자는 status와 함께
  해석해야 한다.
- 모든 terminal status에서 artifact 목록은 비어 있을 수 있다. 성공 시
  artifact 최소 개수, 실패 시 부분 결과의 필수 표시, 재시도 시 이전
  artifact 덮어쓰기 정책은 **UNKNOWN**이다.
- 파일 존재, 실제 digest 일치, actual size 일치, 원자적 쓰기, artifact의
  기준 디렉터리는 이 검증 계층이 확인하지 않는다. 이들은 **UNKNOWN** 또는
  artifact 소유자의 책임이다.

## 6. Idempotency

Phase 3 후보 규칙:

1. `request_id`는 요청의 idempotency key 후보로 사용한다.
2. 같은 `request_id`의 재시도는 요청 payload가 동일할 때만 허용하고,
   재시도도 새로운 `run_id`를 가져야 한다.
3. 같은 `request_id`에 다른 payload가 오면 conflict로 거부해야 한다.
4. receipt는 실행 시도를 식별하는 `run_id`를 포함하고, 소비자는
   `request_id`와 `run_id`의 관계를 기록해야 한다.

하지만 현재 계약에는 `attempt`, `sequence`, `created_at`, idempotency
storage, conflict 응답 형식이 없다. 따라서 **실제 중복 제거는 이번
라운드에서 구현되지 않았고**, 위 규칙은 Phase 3 설계 후보다. 저장소/락/
동시성 수준의 idempotency 보장은 **UNKNOWN**이다.

## 7. Versioning과 backward compatibility

- wire schema `betelgeuze.run_receipt/1.0.0`은 이번 라운드에서 수정하지
  않는다. 기존 유효 receipt(`blocked` + `error` + artifact)와 golden은
  semantic validator를 통과한다.
- semantic profile은 별도 version
  `betelgeuze.run_receipt.semantics/1.0.0`을 가진다. validator 규칙 자체를
  바꾸면 이 version을 올린다.
- additive optional field는 같은 wire major 안에서 논의할 수 있지만,
  status enum/필수 필드/의미 변경은 wire schema version 정책과 함께
  결정한다. 기존 Phase 1 문서의 "additive allowed within major" 원칙을
  유지하되, breaking enum/필수성 변경은 새 minor/major 검토 대상으로 둔다.
- 기존 소비자가 알지 못하는 미래 status를 만나면 기본 strict 검증은
  거부한다. 운영상 필요한 경우에만 `allow_unknown_status=True`를 사용하고,
  이는 "검증을 건너뛴 성공"이 아니라 "status 분류를 소유자에게 위임"하는
  명시적 호환 모드다.
- validator는 입력을 자동 변환하지 않는다. `RunReceipt.from_dict`와
  직렬화 계약의 기존 stable key set/`additionalProperties: false`도 그대로
  둔다.

## 8. 아직 UNKNOWN인 항목

| 영역 | UNKNOWN |
| --- | --- |
| status | wire schema의 status enum 여부, owner별 status 확장 목록 |
| error | error taxonomy 소유자, `code`/`message`/`details` 필수 조합 |
| time | 시계 권위, clock skew, 미래 timestamp 허용 여부 |
| artifact | path 기준 디렉터리/정규화, completeness marker, 성공 시 최소 artifact 수 |
| idempotency | 저장소, 원자성, retry/attempt/sequence 필드, conflict 형식 |
| lifecycle | 실행 전/running 상태의 저장과 전이 API |
| security | receipt 서명/HMAC, 접근 제어, 실행 권한의 영속 감사 |
| ownership | Phase 3에서 `RunRequest`/`RunReceipt`를 확장할 패키지와 버전 승인 절차 |

## 9. Phase 2.2 구현 및 검증 연결

- 구현: `betelgeuze_app/receipt_contract.py`
- 계약 테스트: `tests/unit/test_betelgeuze_app_receipt_contract.py`
- CLI 경계 테스트: `tests/unit/test_betelgeuze_app_cli_contract.py`
- 기존 구조 계약/테스트: `betelgeuze_app/contracts.py`,
  `tests/unit/test_betelgeuze_app_contracts.py`,
  `tests/golden/test_betelgeuze_app_facade.py`

이 문서는 설계 초안이며, Phase 3에서 status/error taxonomy, idempotency,
artifact 완전성, 시간 권위를 확정하기 전까지 wire schema와 제품 실행
동작을 변경하지 않는다.
