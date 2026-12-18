# O24 → Engine V2 이식 대응표 (초안) — 0콜

기준: main `6d7e3b700` crate 44파일(search.rs 691줄, `mod` 24, fixed64_* 아키텍처) vs
후보 `b1ed53c56` crate 32파일(search.rs 13,019줄, `pub mod` 3, selection_api).

## 1. 기능 단위 대응

| # | O24 단위 | Engine V2 현황 | 상태 | 이식 판단 |
|---|---|---|---|---|
| 1 | Typed error kind(T1: Verification/Io, `SearchError::new/io`) | `error.rs` `SearchErrorCode` 존재 | **PARTIAL** | 기존 enum 확장(신규 crate 금지) |
| 2 | 64-slot 매핑(selection_slots, CandidateIndex↔slot, SelectionRank) | `fixed64`(FIXED64_CANDIDATE_COUNT 64, lanes/slots), `sampling_pool`, `fixed64_ranking` | **PARTIAL** | 의미 대응 설계 선행(동일 64 개념, 표현 상이) |
| 3 | Admission 수명주기(token, consume, AlreadyCommitted/RecoveredIncomplete/RecoveryRequired) | `geometric_admission.rs` + "admission" 문자열 78건(개념만) | **ABSENT** | 신규 모듈(기존 search/refine 확장) |
| 4 | Evidence root·marker·receipt·ledger·envelope·partial snapshot | `receipt.rs`만 존재, `evidence_root`/`terminal-commit` 0 | **ABSENT** | 신규 서브시스템(최대 덩어리) |
| 5 | Writer lock(.flock)·claim·owner record | `flock` 0 | **ABSENT** | 4에 종속 |
| 6 | External log·reconcile·generation 간 dedupe | `reconcile` 0 | **ABSENT** | 5에 종속 |
| 7 | Backtracking 수용 정책(R46) | `backtracking.rs` 없음 | **ABSENT** | 연구 이식(제품 기본 비활성) |
| 8 | Research instrumentation(관측·예제·feature) | crate `[features]` 0 | **ABSENT** | 마지막 단계, 기본 비활성 |
| 9 | Trajectory 기록 | `trajectory.rs` 없음 | **ABSENT** | 7과 함께 |

## 2. 이식 순서 (GPT §3.1)

1. main 기준 신규 통합 브랜치 생성
2. 대응표 확정(중복 제거: receipt.rs 확장 여부 등)
3. 순수 계산·자료구조: ① T1 typed error → ② 64-slot 매핑 헬퍼
4. 상태 전이: ③ admission 수명주기 → ④ evidence(lock/claim/marker/receipt/ledger) → ⑤ external log·dedupe
5. 제품 인터페이스 연결(CLI/Facade), ⑥ backtracking·instrumentation(연구 feature 뒤)
6. 테스트·계측 연결 — 단계별 독립 커밋, 후보 브랜치 cherry-pick·디렉터리 교체 금지

## 3. 검증 기준 (GPT §3.2)

| 항목 | 통과 조건 |
|---|---|
| 제품 진입점 | 기존 CLI/API 계약 유지 |
| 모듈 경계 | 중복 엔진·순환 의존성 없음, 기존 모듈 확장 우선 |
| 빌드 | 기존 feature 조합 유지(main crate는 `[features]` 없음) |
| Legacy | 기존 승인 계약·회귀 테스트 유지 |
| 탐색 알고리즘 | O24 불변조건 유지(테스트로 고정) |
| 수치 | 사전 정의 비교 계약·허용오차 |
| 연구 계측 | 제품 기본 실행 비활성 |
| 증거 추적 | 원본 SHA·이식 SHA·환경·해시 연결 |
| 롤백 | 기능 단위 revert 가능 |

## 4. 동결 증거 재사용

- 재사용 가능: 원본 입력/fixture(해시 일치), 역사적 결과(연구 증거), 불변조건(대응 검증 기준), 수치 결과(비교 기준).
- 재사용 불가: 신규 통과 증거, 제품 성능 인증, 기존 merge 승인·evaluator 실행 기록의 승계.
- 원본 증거 수정·덮어쓰기 금지, 신규 검증은 별도 namespace.

## 5. 리스크

- ③–⑥은 Engine V2에 대응물이 없어 신규 작성 규모가 큼(후보 search.rs 약 13k 중 대부분).
- ②의 64-slot 의미 대응은 별도 설계 필요(fixed64 lane/allocation vs selection slot/rank).
- main 보호 규칙 필수 검사에 이 영역이 없어 PR CI는 경로 트리거로만 실행됨.
