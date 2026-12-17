# Wave 19 MAIN 통합 결과 — 요청서 lifecycle와 최신 데이터 계약 결속

이 디렉터리는 Wave 19 MAIN 작업의 정적 통합 증거입니다. 실제 승인·실행·채점·분자 계산은 없습니다.

## 결과 요약

- **요청서 lifecycle 정상화**: `G1–G6` 생성 조건과 `A1–A5` 승인 조건을 분리했다. 실제 저장소 상태는 `DRAFT_BLOCKED`(G1–G5 충족, G6만 미충족)이며 요청서는 생성되지 않았다.
- **G3 갱신**: Wave 18 최종 심의를 `wave18-final-review-intake.json`(sha256 `7448a5bb...`)로 결속해 실행 통제 G3를 충족으로 반영했다. Wave 17 의존성 보고서는 현재 상태의 근거로 사용하지 않는다(`wave17_dependency_report_used: false`).
- **G5/G6 분리**: G5는 9개 미결 항목의 비소프트웨어 종결 기준·증거·승인 범위 확정(Agent A, `ee7868e2...`), G6은 실제 외부/런타임/권위/과학 증거의 현존 여부다. G5가 G6을 대신하지 않으며, 실제 외부 증거 파일은 생성하지 않았다.
- **boolean 엄격 검사**: `bool("false")` 같은 암묵 변환을 금지하고 JSON boolean만 허용한다. 잘못된 boolean·누락/중복/미지원 조건 ID·변조된 메타데이터를 거절한다.
- **합성 E2E**: 요청서 생성기는 모든 조건 충족 시에만 `READY_FOR_APPROVAL`을 생성하며 승인·실행 권한은 부여하지 않는다. `tests/unit/test_r7_wave19_request_lifecycle.py` 21건 통과.
- **패키지 결속 강화**: 생성 조건 6건의 ID·순서·상태·증거 경로/해시·met·detail, `request_contract`, producer/provenance 필드, no-execution 문구, Wave 14 생성 후 재검증 claim까지 패키지 validator가 검증한다. Agent C의 초기 fail-open 반례 4건은 수정 후 모두 거절된다.
- **독립 QA**: Agent C 15건 통과(MAIN lifecycle 21건과 합계 36건). 초기 실패 2개 로그를 보존했으며, Wave 14–18 역사 증거 스냅샷은 `ok=true`(30 dirs/178 files, manifest `44214f36...`)다.
- **전체 회귀**: `python3 -m pytest -q tests/unit/test_r7*.py tests/integration/test_r7*.py` →
  **2183 passed, 1 skipped, 2 warnings in 141.70s**, exit 0.
- **baseline**: Wave 19 baseline 511개 항목 전부 일치(변경 0건). 기존 파일 수정 없이 신규 파일만 추가했다. Wave 14–18 증거는 수정·재핀하지 않았다.

## 입력과 해시

| 입력 | SHA-256 |
|---|---|
| Wave 19 baseline `FILE-SHA.tsv` | `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd` |
| Wave 19 lifecycle evidence manifest | `24cac1e266878de3baa5177726adecae6c8d089e822b97c4e9b7047b0ee6b6c9` |
| Agent A closure criteria manifest | `7131d1570e00d3e6b1fcdf9a52436ad4d8ee7e478739a10f1449eb918fc00b89` |
| Agent B runtime readiness manifest | `b83d52e8978dba5a1e70995e8dde63f876ace1a3fa4ff7d885ab158c2162c8fd` |
| Agent C QA manifest | `722483315c1de235e5d5be1c039237a66b4536d0b13bddc794e39ba1cfec38df` |
| Lifecycle tool | `646cf362de9d0dfecbd775354868896bce9840588ec1cbd4f000697457ad3934` |

## 데이터 계약 현황

- 15 findings: 9 open (8 blocker + 1 gap), 6 closed.
- 116 provenance rows: `SOURCE_CONVERTER_VERIFIED` 58 / `RUNTIME_REQUIRED` 33 / `AUTHORITY_REQUIRED` 21 / `SCIENTIFIC_REQUIRED` 4.
- Wave 19 신규 closure 0건, 실제 제품/권위 객체 생성 0건.
- 9개 미결 항목별 종결 기준·증거·승인 범위·검증 주체는 `r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json`에 명시되어 있다.

## 게이트

| Gate | 상태 |
|---|---|
| Wave 18 production factory P0 | CLOSED |
| Wave 19 G3 실행 통제 | ACCEPTED — synthetic 범위 |
| 요청서 lifecycle | DRAFT_BLOCKED (G6 미충족) |
| 요청서 생성기 | 구현 완료 — 합성 E2E 검증 |
| SF-1C 실행 승인 / 실제 채점 | NOT_AUTHORIZED |
| SF-1B 추가 재진입 | PROHIBITED |
| R7-1C / R8 / Production | HOLD |
| 누적 evaluator | 104회 유지 |

## 파일

- `verification-report.json` — 통합 검증 상세와 해시
- `pytest-union.log` — 전체 R7 회귀 로그(최종 통과 실행)
- `changed-files.tsv` — Wave 19 신규 소스/테스트/문서 및 증거 manifest 목록
- `no-execution-statement.md` — 실행 없음 선언
- `FILE-SHA.tsv` — 이 디렉터리 산출물 manifest
