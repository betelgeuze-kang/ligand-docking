# O24 Engine V2 단위 07 — 착수 전 기준선 확인

상태: `PREFLIGHT_VERIFIED_FOR_IMPLEMENTATION`
판정 근거: GPT `IMPLEMENTATION_APPROVED` (`approval_basis = SUBMITTED_SUMMARY`, `source_preflight_required = true`)

| 항목 | 값 |
|---|---|
| 기준 main | `8d13dde6e698512fda1cd6508a90ec121004e392` (origin/main, 2026-12-09 fetch) |
| 설계 브랜치 | `agent/o24-07-design` `1e0e6b7245e7deccaad9bccf05c3ff8c5fa9372a` |
| 설계 문서 | `docs/o24/r53e-engine-v2-unit7-design.md` sha256 `bf5bb059fbe0412a4351730a39e8975cdde113cecbf7a78920898cbcb1765a78` |
| 미확인 근거 | `O24-R53E-UNIT7-UNVERIFIED-GROUNDS.md` sha256 `c3122ef1b0c7e245d5880b3df99b30f0c2702e4262199f9d7f2b0f9a4356e37d` |
| 구현 승인 요청서 | `handoff-u07-implementation-request.md` sha256 `6522d8769b58229d302b42d4bbcc5b1551d7acad7cfa008971a1701f0be77653` |
| 구현 브랜치 | `agent/o24-unit7-impl` (worktree `integration/o24-u7`, base `8d13dde6e`) |

## 해석 고정 (설계 미세 항목)

- `envelope_sha256` = framed digest `H(domain ‖ 0x00 ‖ u64be(len) ‖ envelope_bytes)`; `envelope_file_sha256` = 제공 파일 바이트의 plain SHA-256. 두 값은 같은 바이트에 대한 **서로 다른 해시**다(설계 §3 표).
- `approval_sha256` = framed digest, `RunIdentity = H(domain ‖ token ‖ envelope_sha256 ‖ approval_sha256)`.
- codec은 **기존 reader의 구조적 결속을 대체하지 않는다**(claim/marker/file digest는 reader가 판정, codec은 의미 결속만 추가).
- claim 1.0 / marker 1.1 스키마 변경 없음. V1(`betelgeuze.docking_selection_*`)은 fail-closed.

## 범위

- 구현: `selection_evidence_codec`(B1–B9) → `selection_run`(opt-in) → T07-01~30 → PR.
- 금지: 기본 제품 경로, PyO3, 검색·평가·랭킹 변경, 실제 evaluator 호출, 과학 실행, main 병합.
