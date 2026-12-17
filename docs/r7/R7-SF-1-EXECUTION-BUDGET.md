# R7-SF-1 Execution Budget and Stop Conditions (Wave 5, MAIN)

Status: `PREPARED / ACTUAL SCORING HOLD`
Companion: `R7-SF-1-SCORING-EXECUTION-REQUEST.md`, `R7-SF-1-EXECUTION-ENTRY.md` (Agent B)

이 문서는 실제 SF-1 채점 4회를 승인하는 문서가 아니다. 승인 artifact가 발급되기
전까지 실행할 수 있는 **비용·중단조건 계약**만 고정한다. 실제 호출 여부는 별도
심의 대상이다.

## 1. 고정 대상 (사전등록, 변경 금지)

| 항목 | 값 |
|---|---|
| 표적 | `1gpk` (PRIMARY, eligible 64) |
| 후보 | `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231` |
| 선택 규칙 | `r7-sf1-preregistered-primary-candidate-id-v1` |
| candidate-set SHA-256 | `948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489` |
| selection record SHA-256 | `5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996` |

선택·추가·교체·재정렬·사후 필터는 금지한다. 실패 시 backfill 없이 중단하고
부분 결과를 그대로 보고한다.

## 2. 호출 예산

| 항목 | 상한 | 근거 |
|---|---:|---|
| scorer 호출 | **4** (후보당 정확히 1회) | 사전등록 4후보, 재시도 없음 |
| attempt wall-clock | **300 s** | Wave 4 요청서 |
| peak RSS | **4 GiB** | Wave 4 요청서 |
| 후보당 내부 재시도 | **0** | 실패는 FAILED로 남긴다 |
| 추가 표적/후보 | **0** | 프로토콜 위반 |

- 1회 호출이 300 s를 넘거나 RSS 4 GiB를 넘으면 그 호출을 실패로 기록하고
  **즉시 중단**한다(나머지 후보는 `NOT_RUN`).
- 4회 한도는 ledger의 claim/started 예약으로 강제된다(재시작 후 replay 거부).
- 물리 비용은 scorer backend에 따라 달라지므로, 승인서에는 측정 전 **placeholder**
  예산을 두고 실제 첫 실행 전에 mock/소형 측정으로 보정하지 않는다(사전등록
  원칙). 첫 승인 실행은 4회 소액 스모크로 제한한다.

## 3. 비용 모델 (MAIN)

R7-1C에서 정의한 `SearchCostEstimate`와 동일한 p50 기반 모델을 쓴다.

```
scorer_cost ≈ p50(per-call seconds) × 4 + ledger_overhead + I/O overhead
ledger_overhead ≈ 4 × (claim write + started write + result publish)
```

- 실제 per-call seconds는 승인 전 측정 금지 대상(scorer 호출)이므로 **unknown**으로
  두고, 승인서에는 300 s/호출 상한만 고정한다.
- 실행 후 실측값은 evidence에 기록하되, 이미 본 결과로 후보를 바꾸지 않는다.

## 4. 실패 회계

| 상태 | 의미 | 분모 |
|---|---|---|
| `SCORED` | 정상 점수 1회 | 포함 |
| `FAILED` | scorer 예외/타임아웃/RSS 초과 | 포함 |
| `NOT_RUN` | 예산·중단으로 미실행 | 포함(총 4) |
| `APPROVAL_REUSED` | 이미 소비된 approval | 실행 거부 |

- 총 분모는 항상 4다. 실패 후보도 `attempted=4`로 보고한다.
- successor에 원본 점수를 상속하지 않는다(각 후보 독립 레코드).
- 실제 결과와 mock/synthetic 결과가 섞이면 실행 전체를 무효로 한다.

## 5. 승인 artifact 필요 필드 (체크리스트)

1. `approval_sha256`, `request_sha256`
2. `.worktrees/r6` 소스 트리 SHA(실행 코드 커밋 SHA; 커밋 금지 상태에서는
   실행 코드 파일 SHA 집합)
3. selection record SHA(위 표) + candidate-set SHA(위 표)
4. scorer identity pins: `scorer_v1.py` SHA, native extension SHA, `Cargo.lock` SHA
5. `max_calls=4`, `wall_clock_limit_s=300`, `max_peak_rss_bytes=4 GiB`
6. 리소스·중단조건 서명(본 문서 SHA 포함)
7. ledger 루트 경로와 claim 소비 규칙

필드가 하나라도 비면 실행 진입점은 첫 호출 전에 거절해야 한다(Agent B 구현).

## 6. 남은 게이트

- [ ] Agent B `SF1_EXECUTABLE_READY_FOR_REVIEW` 통과, 독립 QA(Agent C) 통과
- [ ] MAIN 승인 artifact 발급(SHA 고정)
- [ ] 사용자 실제 채점 승인
- [ ] 첫 실행 후 결과·실패 회계·비용 실측 보고
