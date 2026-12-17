# R7 증거 보존·재-pin 정책 (MAIN, Wave 2)

결정: 과거 증거 번들은 **재-pin하지 않는다**. 과거 매니페스트를 현재 소스에 맞춰 갱신하면
실행 당시의 추적 가능성이 훼손된다.

| 상태 | 의미 |
| --- | --- |
| `CURRENT_VERIFIED` | 현재 소스와 매니페스트가 일치 (현재 Wave 신규 매니페스트) |
| `HISTORICAL_SOURCE_DRIFT` | 과거 실행 당시 매니페스트는 보존, 현재 소스와 불일치 (후속 계약·소스 변경 때문) |
| `HISTORICAL_REPRODUCTION_UNVERIFIED` | 당시 소스를 복원할 수 없어 현재 코드 기준 재현 검증 불가 |

- 과거 번들(`r7-1a2`, `r7-1a3b`, `r7-1b`, `r7-1b-rev2`, `r7-1b-rev3`, `r7-1b-rev4`, `r7-1b5`)의
  원본 `FILE-SHA.tsv` 및 산출물은 수정하지 않는다.
- 현재 Wave 증거(`r7-1b7`, `r7-sf-wave2`, `independent-review/wave2`, `r7-parallel-integration-w2`)는
  신규 매니페스트를 발행한다.
- 상태 목록은 `r7-evidence/archive-status.json`에 기계가독 형식으로 기록한다.
- 과거 번들에 대한 감사 결과는 `r7-evidence/independent-review/`의 `validate-*.json`, `reproduce-*.json`에
  보존된 원 기록을 그대로 인용한다.
