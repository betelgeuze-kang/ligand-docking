# R7-SF-1 실행 예산 문서 용어 정정 (MAIN, Wave 7 errata)

Status: `ERRATA_ADDENDUM` — 원본 `docs/r7/R7-SF-1-EXECUTION-BUDGET.md`는
`r7-evidence/r7-parallel-integration-w5/FILE-SHA.tsv`에 해시가 동결되어 있으므로
수정하지 않는다(기존 증거·매니페스트 불변 원칙). 이 문서가 원본 §2·§4·§5의
"peak RSS 4 GiB" 표현을 대체한다.

## 정정 내용

| 원본 표현 | 정정 |
|---|---|
| "peak RSS 4 GiB 상한" | **주소 공간 상한 4 GiB (`RLIMIT_AS`)** |
| "RSS 4 GiB 초과 시 실패" | 주소 공간 상한 초과(mmap/alloc 실패 포함) 시 실패 |
| `max_peak_rss_bytes=4 GiB` | `max_address_space_bytes=4 GiB` + **관측 peak RSS는 별도 필드** |

- `RLIMIT_AS`는 프로세스의 **가상 주소 공간** 상한이며, 관측 peak RSS와는 다른
  지표다. 문서·보고서·승인서에서 두 값을 동일 지표로 표기하지 않는다.
- 실행 결과에는 `max_address_space_bytes`와 `max_observed_rss_bytes`를 별도
  필드로 기록한다(Agent B Wave 7 구현: `external_real_scorer_entry.py`).
- 승인 artifact의 예산 필드는 `max_address_space_bytes=4 GiB`를 사용하고,
  관측 RSS는 실행 후 기록용이며 사전 상한으로 대체하지 않는다.
- 그 외 호출 예산(4회, 후보당 1회, wall 300 s, no-retry, 분모 4 보존)은 원본과
  동일하다.
