# R7 검색·채점 비용 모델 및 호출 예산 (MAIN, Wave 7)

Status: `STATIC_PLAN` — 실제 호출·검색 실행 없음. 누적 NativeScorerV1 호출 **104회**
(이번 문서 작성으로 0회 추가).

## 1. SF 실험 사다리 — 외부 후보 채점

| 단계 | 범위 | 최대 신규 evaluator 호출 | 비고 |
|---|---|---:|---|
| SF-0 | synthetic·mock | 0 | scorer mock만 사용 |
| SF-1A | 1gpk 원본 4개 입력 준비 | 0 | scorer 물리적 차단 |
| SF-1B | common context·proposal 동결 | 0 | DockingProposal fingerprint 최초 생성 |
| SF-1C | 1gpk 적격 후보 4개 실제 채점 | 4 | 승인 시 4 호출, 초과 금지 |
| SF-2 | 1gpk original/successor 비교 | 8 | 4 + 4, 필요 시 별도 승인 |
| SF-3 | 다중 표적 전체 비교 | 모집단 확정 후 산정 | 아래 참고 |

SF-3 산정 근거(현재 확정 모집단): PRIMARY 적격 후보 1gpk 66, 2xb8 61, 3b27 71,
3uo4 53 = 251. original+successor처럼 두 입력군을 각각 채점할 때 상한은
`2 × 251 = 502`회이며, 4ivc의 copy-equivalence 미확정 행(71)은 PRIMARY에서
제외되어 이 예산에 포함하지 않는다. 승인 없는 backfill·사후 기준 완화 금지.

## 2. SF 외부 채점 실행 예산 규칙

1. 승인 artifact는 `max_calls`, `candidate_ids`, `target_id`, `context_sha256`,
   `scorer_identity_sha256`, `approval_sha256`을 고정하고 단일 사용(claim)이다.
2. 예산 소진 시 `BUDGET_EXHAUSTED`, claim 재사용 시 `APPROVAL_REUSED`로 중단.
   처방 없음: 1건 실패 시 전체 호출 중단, 부분 산출물은 보존하되 재시도 없음.
3. 미실행 후보는 `NOT_RUN`으로 회계 필수. 분모 = `total = len(candidate_ids)`.
4. `reserved`·`completed`·`failed`·`not_run`의 합은 `total`과 같아야 한다.
5. 중복 pose는 실행 전에 제거하지 않고 `NOT_RUN`으로 보존한다.
6. 호출별 wall cap 60초, 누적 300초, 프로세스 격리 supervisor 사용.
7. 주소 공간 상한(`RLIMIT_AS`, 4 GiB)과 관측 peak RSS는 서로 다른 지표이며
   각각 별도 필드로 기록한다.
8. 각 호출은 `proposal_fingerprint_sha256`, `context_fingerprint_sha256`,
   `config_sha256`, `backend_identity_sha256`을 반환 score record에 결속한다.
   proposal/context/config/backend가 일치하지 않으면 score는 무효다.

## 3. R7-1C 실제 검색 비용 모델

- 검색 계획 `ProductSearchPlan`에서
  `planned_attempts = len(candidate_ids) × len(seeds)` (solver 호출의 상한),
  `internal_evaluator_upper_bound = planned_attempts × scorer_calls_per_attempt`
  (기본 seeds `(0,)`, scorer_calls_per_attempt 1 → 후보 4개는 1 generation당 4회).
- baseline과 relaxed를 모두 실행하는 검색은 generation별 상한을 합산한다
  (후보 4개·seed 1개 기준 후보 8회).
- 요청서에는 `seeds`, `scorer_calls_per_attempt`, `planned_attempts`,
  `internal_evaluator_upper_bound`, `max_attempts`를 모두 명시하고,
  `internal_evaluator_upper_bound`를 승인 예산 이하로 제한한다.
- 계약 위반·예산 초과·요청 시드/후보 불일치 시 실행하지 않는다.
- 실패·timeout·budget 소진 시 추가 solver 시도나 자동 재검색을 하지 않는다.
- 검색 행 점수는 successor score로 상속하지 않는다. R7-1C handoff는
  `score_status`만 운반하고 외부 채점은 별도 SF 단계다.

## 4. 중단 조건 (공통)

| 조건 | 동작 |
|---|---|
| 승인 artifact 누락·만료·필드 mismatch | 실행 전 거절 |
| 동일 claim/run-id 재진입, 기존 산출물 존재 | 덮어쓰기 없이 거절 |
| SHA/identity/config 불일치 | 즉시 중단·기록 |
| 첫 호출 실패 | 전체 중단(no retry), 실패·미실행 분모 보존 |
| wall/메모리/timeout | supervisor kill, 호출 `failed`, 자동 재시도 금지 |
| 예산 소진 | `BUDGET_EXHAUSTED`, 부분 결과 보존 |

## 5. 현재 승인 상태

- SF-1A 실행: **HOLD** (초안 `R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md`는 승인 아님)
- SF-1B/SF-1C/SF-2/SF-3 실제 실행: **HOLD**
- R7-1C 실제 검색 실행: **HOLD** (코드·계약·dry-run 준비만 승인)
- production 활성화·커밋·병합·푸시: **HOLD**
