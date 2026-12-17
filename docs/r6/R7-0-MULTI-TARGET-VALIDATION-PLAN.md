# R7-0 — 다중 표적 검증 설계 (설계 전용, 실행 미승인)

작성 2026-12-14 · R6-6 보정 라운드 · 상태: **설계 승인 요청 / R7-1 이후 HOLD**

## 1. 목적

6YQW·1P62 단일 표적 진단에서 관측된 개선(P0~P2)이 **다른 표적에서도 재현되는지**를
판단한다. 이 문서는 설계와 입력 목록 준비까지만 다루며, 실행은 별도 승인 대상이다.

## 2. 개발 집합과 독립 평가 집합의 분리

| 구분 | 표적 | 사용 이력 | 용도 |
| --- | --- | --- | --- |
| DEV | 6YQW | G2-3B 진단·보정 반복 | 개발·회귀 |
| DEV | 1P62 | R6-4/R6-5 반복 확인 | 개발·회귀 |
| EVAL | 미지정 (후보 3–5개) | R6 이전 사용 이력 없음 | 독립 평가 |

* 6YQW·1P62는 **독립 평가 지표에 포함하지 않는다**. 개발 근거로만 쓴다.
* EVAL 후보는 R7-1 착수 시점에 잠그고, 선정 후에는 구조 변경·수동 보정을 금지한다.
* 표적 선정 기준: (a) polar-H·H-bond가 병목인 계열 1개 이상, (b) 무거운 원자 충돌
  완화가 병목인 계열 1개 이상, (c) native-like RMSD < 1 Å 후보가 존재하는 표적 우선.

## 3. 평가 계약 (초안)

1. **RMSD 주지표**: receptor 좌표계 고정 docking RMSD (원본 native 기준).
   `aligned_conformer_rmsd`, `relaxation_displacement_rmsd`는 보조 지표로 병기한다.
2. **successor 공정 비교**: 원본 점수와 successor 점수를 섞지 않는다. successor는
   `NOT_SCORED`로 유지하고, 재채점은 **R7-1B의 별도 승인 절차**를 따른다.
3. **ranking 지표**: top-1/native-like recall, 점수-거리 순위 상관(Spearman), 6YQW에서
   관측된 "멀수록 높은 점수" 역전 빈도.
4. **실행 경로**: `production_default`(disabled)와 opt-in joint 경로를 동일 입력·동일
   seed로 병렬 실행하고, 기존 결과·receipt가 바뀌지 않았음을 digest로 확인한다.
5. **비용**: 표적당 wall time, peak RSS, scorer 호출 수를 기록한다. scoring은 단계별로
   분리한다 — R7-0·R7-1A는 **신규 채점 0회**, R7-1B 재채점은 별도 승인.

## 4. 단계와 게이트

| 단계 | 내용 | 상태 |
| --- | --- | --- |
| R7-0 | 표적 선정·계약 확정·입력 목록 동결 | **승인 요청** |
| R7-1 | 기존 경로 vs 신규 경로 비교 검증 | HOLD |
| R7-2 | 실패·회귀·비용 분석 | HOLD |
| R8 | scoring 모델 변경 심의 | HOLD |

## 5. 금지·제한 (R6-6 유지)

- 신규 evaluator 호출 금지 (누적 104 유지)
- 실제 분자 실행·채점·도킹 금지
- 생산 기본 경로 승격 금지
- 커밋·병합·푸시 금지

## 6. 산출물 (R7-0 완료 정의)

- [ ] EVAL 표적 목록과 각 표적의 입력 파일 SHA
- [ ] 평가 계약의 기계 판독 가능한 스키마(초안은 본 문서 §3)
- [ ] R7-1 실행 계획서(승인 시)

## 7. R6-7 재심 반영 — 평가 계약 확장 (2026-12-14)

### 7.1 기존 엔진 vs 신규 기능 비교 행렬

| 항목 | `production_default`(disabled) | opt-in joint H 경로 | 판정 |
| --- | --- | --- | --- |
| 결과 객체 | sealed `DockingPipelineResultV1` | 변경 없음(별도 successor) | receipt SHA 동일 필수 |
| 검색 점수 | 그대로 | successor `NOT_SCORED` | 점수 혼합 금지 |
| 좌표 | refinement post coordinates | 동일 시작 좌표 + H만 이동 | docking RMSD로 비교 |
| 실패 행 | 정상 attempt 전부 보존 | 동일 | 실패율 분모 일치 필수 |
| receiver/topology | prepared request | 동일 request에 결속 | 불일치 시 거절 |

### 7.2 지표 정의 (기계 판독 대상)

| 지표 | 정의 | 방향 |
| --- | --- | --- |
| `docking_rmsd` | receptor 프레임 고정, 원본 native heavy-atom RMSD | 낮을수록 |
| `failure_rate` | 실패 attempt / 전체 attempt (상태별 분해) | 낮을수록 |
| `candidate_retention` | 검증 통과 후보 수 / 제출 후보 수 | 높을수록 |
| `native_like_recall@k` | RMSD ≤ 2 Å 후보가 top-k 내 존재 비율 | 높을수록 |
| `ranking_inversion_rate` | 점수 상위인데 RMSD가 더 큰 쌍의 비율 | 낮을수록 |
| `wall_time_s`, `peak_rss_mb` | 표적당 실행 비용 | 낮을수록 |
| `scorer_calls` | 단계별 신규 scorer 호출 수 (R7-0·R7-1A: 0 / R7-1B: 승인 상한) | 단계 상한 준수 |

### 7.3 실행 예산·중단 조건 (R7-1 승인 시 적용)

- 표적당 기본 예산: 후보 ≤ 64, refinement 단계 ≤ 64, wall time ≤ 15분(개발 머신 기준).
- 중단 조건: (a) 동일 seed에서 2회 연속 결과 digest 불일치, (b) successor 좌표가
  검증 규칙을 위반해 1건이라도 통과, (c) R7-1A에서 scorer 호출 수 > 0, (d) 실패율이
  disabled 경로 대비 +10%p 초과 → 해당 표적 보류 후 원인 기록.
- 실패한 attempt는 삭제하지 않고 receipt에 남긴다. 분모 불일치가 발견되면 전체 실행을
  무효화한다.
- EVAL 표적은 R7-1 착수 시 SHA로 동결하며, 동결 후 구조·좌표 수동 보정 금지.

### 7.4 선행 조건 (R6-7 산출물)

- [x] 실제 sealed 타입 수용·stand-in 거절 (R6-7)
- [x] 정상 post-refinement 좌표 → successor 생성 통합 테스트 (R6-7)
- [x] receptor·ligand topology 결속 및 혼입 거절 (R6-7)
- [ ] EVAL 표적 목록 SHA 동결 (R7-1 승인 대기)

## 8. R7-0 보강 — successor 품질 지표와 ranking inversion 사전등록

### 8.1 successor 품질 지표 (P1 주장의 검증 조건)

기존 지표는 "기존 경로 대비 비교"만 측정한다. 아래는 successor 자체의 물리적 타당성을
측정하며, P1 joint relaxation이 실제로 개선인지 판단하는 데 필요하다.

| 지표 | 정의 | 합격 기준(초안) |
| --- | --- | --- |
| `successor_energy_non_worsening` | pre-relaxation baseline(동일 functional) 대비 최종 에너지 증가량 ≤ 0 | 후보의 100% |
| `h_bond_geometry_preserved` | 원본에서 성립한 donor–acceptor 거리/각도가 successor에서도 허용 범위 유지 | 기존 H-bond의 ≥ 95% 유지 |
| `new_clashes_heavy` | successor에서 새로 생긴 heavy-atom clash 수 (거리 < 합 반지름 0.9) | 0 |
| `new_clashes_polar_h` | 새로 생긴 polar-H clash 수 | 0 |
| `fixed_atom_displacement` | 고정 원자(ligand heavy, 고정 receptor 원자) 변위 | ≤ 1e-6 Å |

이 지표는 R7-1 실행 전에 스키마로 고정하고, 측정 스크립트는 실행 승인 후 작성한다.

### 8.2 ranking inversion — 사전등록 판정 (필수)

R7-0은 "인프라 구축"과 "성능 개선"을 분리한다. 아래를 R7-1 실행 전에 동결한다.

| 구분 | 정의 |
| --- | --- |
| 진단 대상 | 6YQW·1P62 (DEV, 개선 주장 판정에 사용하지 않음) |
| 측정값 | `inversion_rate_before` / `inversion_rate_after` (score 상위인데 docking RMSD가 더 큰 쌍의 비율) |
| 성공 판정 | **EVAL set에서** inversion rate가 기존 경로 대비 유의하게 감소할 때만 성공으로 보고 |
| 금지 | "sealed binding·지표·테스트를 갖췄다"는 사실만으로 R6/R7 성공을 주장하지 않는다 |
| 실패 시 처리 | EVAL에서 개선이 없으면 R7-0/R7-1의 성과는 "계측 인프라 완성"으로 한정 보고하고, 성능 개선은 R8로 이관한다 |

이 사전등록은 결과를 본 뒤 기준을 바꾸는 사후 합리화를 막기 위한 것이다.

## 9. 평가 단계 분리 (심의 반영 — 채점 0회와 순위 판정의 모순 해소)

successor가 `NOT_SCORED`이고 신규 채점이 0회인 단계에서는 ranking inversion rate를 계산할 수
없다. 따라서 평가를 아래처럼 분리한다.

| 단계 | 검증 목적 | 신규 채점 | 산출 |
| --- | --- | --- | --- |
| R7-0 | 평가 집합·계약·예산 동결 | 0 | 목록 SHA, 계약 스키마, 예산표 |
| R7-1A | 저장 CASF 후보 입력·기하·좌표 전달 검증(파이프라인 미호출) | 0 | 검증 TSV, 실패 분모 |
| R7-1B | 동일 후보 보정 전후 점수 비교 (별도 승인) | 승인 상한 내 | 전후 점수·순위 표 |
| R7-1C | 원본 receptor·ligand로 엔진 검색·refinement 검증 (별도 승인) | 별도 산정 | 검색/refinement 로그 |
| R7-2 | 순위 역전·일반화·비용 판정 (저장 결과 분석) | 0 | inversion rate, 비용 리포트 |

- R7-1A의 RMSD는 **좌표 불변성 검증 지표**로만 쓴다(heavy atom 고정이므로 원칙적으로 불변;
  변하면 결함으로 처리).
- R7-1B에서야 비로소 재채점 기반 **RMSD 분포·순위 변화**를 평가한다.
- "채점 없이 성능 개선을 주장하지 않는다"를 계약 문구로 고정한다.

## 10. 실행 예산표 (초안 — 승인 시 확정)

| 단계 | 표적당 후보 상한 | refinement 단계 상한 | 신규 scorer 호출 | wall 상한 | 실패 시 |
| --- | --- | --- | --- | --- | --- |
| R7-0 | 0 (설계) | 0 | 0 | — | 설계 보완 |
| R7-1A | 원본 64–85 전체 | 0 | 0 (파이프라인 미호출) | 10분 | 표적 보류·기록 |
| R7-1B | 원본 전체 | successor 전체 | ≤ 2×후보(승인 후, 720/716 추정) | 30분 | 표적 보류·기록 |
| R7-1C | 엔진 분모 64 | 엔진 계약 | 별도 산정 | 15분 | 표적 보류·기록 |
| R7-2 | 0 (분석) | 0 | 0 | 10분 | 분석 재현 실패 기록 |

- 호출 상한은 **표적별**로 적용하고, 전체 라운드 누적은 별도 행으로 집계한다.
- 실패한 attempt는 삭제하지 않는다. 분모(전체 attempt)는 상태별로 보존한다.

## 11. 집계·동률·중복 처리 규칙

1. **정렬·동률**: 생산 계약과 동일하게 **score asc → proposal_index asc → candidate_id asc**
   만 사용한다(정보 누출 방지: native RMSD를 동점 해소에 쓰지 않는다). float64 hex 동일 값은
   동률로 보고, 위 3키 순서로만 해소한 뒤 규칙 적용 전후 순위 변화를 기록한다.
2. **중복 구조**: 동일 `ligand_system_sha256` + 동일 `receptor_system_sha256` 조합은 하나의
   실행 단위로 센다. 구조가 같고 seed만 다른 경우는 별도 실행으로 세되 집계 시 그룹화한다.
3. **표적별 vs 전체 집계**: 표적별 결과를 먼저 기록하고, 전체 집계는 표적별 값의 평균과
   분산을 함께 보고한다. 표적 수가 3–5개인 파일럿에서는 전체 평균만으로 성능을 주장하지 않는다.
4. **사용 이력**: DEV(6YQW·1P62)는 개발 근거로만 쓰고, EVAL·파일럿 판정에는 포함하지 않는다.
   사용 이력이 불명한 표적은 EVAL 후보에서 제외하거나 별도 "불명" 목록으로 보존한다.
