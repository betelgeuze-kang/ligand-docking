# O24 → Engine V2 이식 1단위: T1 typed error

기준: main `6d7e3b700` (worktree branch `agent/o24-engine-v2-port`).

## 1. 원본

- 원본 커밋: `agent/docking-search-v2` `b1ed53c56` (`src/error.rs` 79a41c09…).
- 원본 설계: 종류는 **생성 지점**에서 붙는다(`SearchError::new` → Verification, `SearchError::io` → Io). 문자열 추론·함수 전체 `map_err` 없음. reconcile은 Io만 전파하고 verification은 UNKNOWN으로 접는다(R53D-B T2).

## 2. 이식 내용 (additive)

| 항목 | Engine V2 반영 |
|---|---|
| `SearchErrorKind { Verification, Io }` | `#[non_exhaustive] pub enum` 신규 |
| `SearchError::new` | 기존 시그니처 유지, `Verification` 부여 |
| `SearchError::io(code, detail)` | 신규 (crate 원본은 `pub(crate)`였으나 제품 계층 호출을 위해 `pub`) |
| `kind()`, `is_io()` | 신규 |
| `code()`, `detail()`, `Display`, `Error` | 불변 |
| `SearchError` 필드 | `kind` 추가 — 필드는 비공개라 외부 구조체 리터럴 영향 없음 |
| `PartialEq/Eq` | `kind` 포함 — 동일 code/detail이라도 종류가 다르면 불일치(테스트로 명시) |

`src/lib.rs` 공개 use에 `SearchErrorKind` 추가. 그 외 파일 변경 0.

## 3. 검증 (CI와 동일 명령, offline)

| 명령 | 결과 |
|---|---|
| `cargo fmt --all -- --check` | PASS |
| `cargo clippy -p betelgeuze-docking-search --all-targets --locked -- -D warnings` | PASS |
| `cargo test -p betelgeuze-docking-search --all-targets --locked` | **121 passed / 0 failed** (lib 48 + 통합 73) |
| 신규 테스트 | `error::tests::{new_constructor_is_verification, io_constructor_preserves_code_and_marks_kind, same_code_and_detail_with_different_kind_are_not_equal}` 3/3 |

기존 121건 전부 유지 → 회귀 없음. evaluator 호출 0.

## 4. 이식하지 않은 것 (다음 단위)

- runtime 내 Io 발생 지점 배선(현재 crate에 파일시스템 I/O 없음 — 증거 계층 도입 시 함께).
- O24 evidence/reconcile 코드 자체 — 단위 3·4(admission/evidence)에서.
