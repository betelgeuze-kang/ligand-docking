# R7 SF-1B Wave 12 실행 통제 및 승인 초안

상태: **PENDING_APPROVAL** — 이 문서는 승인서가 아니며, 사용자 명시 승인 없이는 실제 SF-1B 재진입을 실행하지 않는다.
작성: MAIN (Wave 12). 범위: 실행 통제와 승인 패키지 준비만 수행. 실제 분자 로드·채점·도킹·최소화 없음. 누적 evaluator 104 유지.

## 1. 승인 요청 범위

| 항목 | 값 |
| --- | --- |
| 대상 | SF-1B prepared-artifact reentry **1회** |
| 표적 | `1gpk` |
| 후보 | `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231` (고정 순서) |
| 입력 | `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/`의 저장 SF-1A 산출물만 |
| CASF 재열람 | 금지 |
| SF-1A 재준비 | 금지 |
| 출력 | `r7-evidence/r7-sf1b-1gpk-001/reentry.json` (존재 시 즉시 거절) |
| evaluator | 0회 (누적 104 유지) |
| scorer·native | 0회 |
| 최소화·도킹 | 0회 |
| retry·backfill | 0회 |

승인 요청기(approval request)는 `r7-evidence/r7-sf1b-wave12-approval/approval-request.json`에 있으며 `status=PENDING_APPROVAL`이다. `approval_id`는 `r7-sf1b-1gpk-001`이다.

## 2. 실행 명령

```bash
python3 tools/r7/run_sf1b_prepared_reentry.py \
  --run-dir r7-evidence/r7-sf1a-1gpk-001/sf1a-run \
  --out r7-evidence/r7-sf1b-1gpk-001/reentry.json \
  --expected-target 1gpk \
  --expected-candidates 1gpk_159,1gpk_182,1gpk_194,1gpk_231
```

CLI 자체에는 승인 게이트가 없다. 승인 여부는 실행 전 사용자 승인과 승인 산출물로 통제하며, 실행은 Main이 단일 1회만 수행한다.

## 3. 입력 결속 (SF-1A 산출물)

`artifact-pins.json`이 고정값을 담는다. 요약:

- `artifact_manifest.json` SHA-256: `2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3`
- `result.json` 파일 SHA-256: `fb70da27e23d2fc95aafa4586e5a5d1dc373957725614c39924e5d3d5d01d4c9`
- manifest `run_identity.approval_sha256`: `5e557127cfa40c5fda6b42eae56a93d3e76a766e53758e415261282a8c859eb0`
- manifest `run_identity.claim_sha256`: `cfb900175d6275c3c292992569313799c2dc1272ae2c93607c8ebe1058179faa`
- run status: `COMPLETED`, complete `true`, 4/4 candidates, 28 artifact files
- 각 후보 37 atoms (18 heavy + 19 explicit H), H geometry 영속화는 Wave 12 Agent A에서 보강됨 (기존 산출물 불변)
- `cli-run.log` 복구 SHA: `6b27a7fe0d6addbacb8956ebf18947ba57041cf2f06859bdba6e60f303e5e3eb`

신규 SF-1B 산출물은 위 입력 SHA·manifest `run_identity`·후보 순서를 재검증한 뒤에만 생성한다. 상세 결속은 `artifact-pins.json` 참조.

## 4. 소스 고정 (W12 현재 worktree vs W11 baseline)

`source-pins.json`은 승인 시점의 W12 현재 소스 SHA와, Agent A 수정 이전의 W11 baseline 스냅샷 SHA(`r7-evidence/r7-sf1b-wave12-baseline/`, manifest SHA `e76d48e6...`)를 함께 기록한다.

W11 대비 W12에서 바뀐 파일 4개 (Agent A H-geometry 영속화):

| 파일 | W12 SHA-256 |
| --- | --- |
| `betelgeuze_engine_v2/docking/r7_1gpk_preparation.py` | `e851aaa9605798b9bebd4353371455f8e885d85dcf485ca3771c59cd6f0e57a3` |
| `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py` | `0ac26f7eaa0626819382da78a2c06169c865c683ed08e8ecb6c7d19cbfd10187` |
| `betelgeuze_engine_v2/docking/r7_1gpk_preparation_worker.py` | `ce208960fe582d4ddd9bbb471013aabaeae08812673ea8cb9c6903d9c27b8f7e` |
| `betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py` | `f4cf803d1682c0fbcbcd20a7b9da3182ba8332528a1de6fedcff5ed8663ae0f1` |

변경되지 않은 SF-1B 경로 파일:

- `r7_sf1b_prepared_context.py` `d9c7febb240353be6ad5e369ac7008ee5b41049e038c01a1d020a6242575a79f`
- `r7_sf1b_prepared_run.py` `4e57d704a37f9352cdb7422e7920bcb501e751a09e24ab7b75c0193174814bf8`
- `r7_sf1a_molecule_artifact.py` `4b1f3cd8b43a8d2f80af8c626b73734a3e85cd73b552a0d0e19966b3c96b1c67`
- `tools/r7/run_sf1b_prepared_reentry.py` `448c4f420ac8135aed07e77fd29de970f6ca296f48f9d8b66e911bdc9736eef4`
- `tools/r7/check_sf1b_readiness.py` `cef39d3b2a4ff358f3d362c8fb74dc0b404a7c5eaafac8c46d04708eaf2caac9`

기준 소스는 `r7-evidence/r7-sf1b-wave12-baseline/`에 보존돼 있다. 승인 후 실행은 현재 W12 소스 SHA로 결속한다. baseline은 변경 대조 감사용이다.

## 5. 정적 준비 상태

`python3 tools/r7/check_sf1b_readiness.py` → `READY` (ready=true, evaluator_calls=0, cumulative=104, artifact_state=READY). 결과는 `r7-evidence/r7-sf1b-wave12-approval/readiness.json`에 저장했다. 이 검사는 소스 계약과 산출물 메타데이터만 읽고 분자 payload를 열지 않는다.

## 6. SF-1C 연결 상태 (중요)

Wave 12 Agent B의 SF-1B→SF-1C 정적 호환성 검토는 **BLOCKED** (11 BLOCKER, 4 GAP)이다. SF-1B의 `AuthenticatedContext`는 제품 `ExternalScoringContext` 필드 11개가 없고, proposal fingerprint 체계(9-key vs 13-key)도 호환되지 않는다. 따라서 본 승인 요청은 **SF-1B 재진입 단독**이며 SF-1C 채점 승인이 아니다. SF-1B 산출물은 `r7-sf1b-native-worker-request/1.0.0`이 아닌 별도 계약으로 남으며, 제품 worker에 직접 투입할 수 없다.

## 7. 금지 및 중단 조건

- SF-1A 증거 변경·재실행 금지, 기존 receipt 사후 수정 금지.
- 원본 CASF 파일 접근·SF-1B 재시도·backfill 금지.
- NativeScorerV1/ChemistryPoseScorerV1 호출, 최소화·도킹 금지.
- production 활성화·커밋·병합·푸시 금지.
- 실행 중 오류·불일치 발생 시 산출물을 남기고 즉시 중단하며 재시도하지 않는다.
