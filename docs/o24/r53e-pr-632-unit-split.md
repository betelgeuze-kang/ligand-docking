# PR #632 단위별 분리 계획

현재 #632는 **장기 통합 Draft**(연속 이력)로 유지하고, 실제 main 병합은 단위 PR로 분리한다. #632는 일괄 병합하지 않고, 모든 단위 PR 병합·최종 검증 후 추적 기록으로 종료한다.

| 단위 | 내용 | 선행 조건 | 병합 형태 |
|---|---|---|---|
| U1 | T1 typed error (`8b96a5e57`) | — | 단독 PR 가능 (기존 API additive) |
| U2 | selection_slots 64-slot 구조 검증 (`56ada6110`) | U1 | 단독 PR (run 경로 미연결) |
| U3 | 64-slot 의미 대응 계약 (`62480eb83`) | U2 | U2와 함께 병합 가능(계약 문서 동반) |
| U4 | admission 계약 + evidence I/O (lock/claim/marker/receipt) | U3, 단위04 초안 승인 | U2/U3와 분리 — 영속 상태 도입 PR |
| U5 | external log·reconcile·cross-generation dedupe | U4 | U4 병합 후 |
| U6 | 장애·동시성 통합 검증 | U5 | 테스트 증거 PR(코드 변경 없음) |
| U7 | 실제 run 경로 연결(기본 비활성, 명시 활성화) | U6 승인 | feature flag PR + 제거 시점 문서 |
| U8 | 과학적·제품 회귀 검증 | U7 | 증거 문서 PR |

규칙:
- 호출되지 않는 미완성 코드·고립 공개 API를 main에 대량 축적하지 않는다. 각 단위는 그 단위에서 소비되는 API만 공개한다.
- 함께 병합돼야 하는 기능은 같은 PR에 포함하되, 단위 번호만으로 기계적 분리하지 않는다(U2+U3는 한 PR 권장).
- 모든 PR 본문에 `검증 commit SHA`와 CI 결과를 기록한다.
- #632는 최종 종료 시 `SUPERSEDED_BY: U1..U8 PR 링크`로 기록한다.

현 상태: #632 head `62480eb83`(U3), U1·U2·U3 커밋 포함.
