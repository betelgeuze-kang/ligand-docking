# R8 Polar-H 모델 변경 사전등록 (MAIN, 정적 설계)

목적: R8에서 scoring 모델 변경을 심의 받기 전에 가설·지표·기각 기준을 고정한다.
이번 라운드에서는 설계 문서만 작성하며 모델·가중치·production은 변경하지 않는다.

## 1. 배경 (6YQW G2-3B 진단, 수정 반영)

- 기존 `GetBestRMS` 보고값(aligned conformer RMSD)과 실제 receptor-frame docking RMSD를 분리.
  정정 후 gnina-4 2.839 Å / vina-4 3.496 Å (C score −21.6746 / −19.5282)로 상위 점수 후보가
  native에서 2.8~3.5 Å 떨어져 있었다.
- B0→C 회복의 대부분은 R 단계(receptor-aware H relaxation)에서 발생(gnina-4 약 98.1%).
  vina-4는 C 단계에서 악화. heavy relaxation은 후보 간 일관된 개선이 없었다.
- 남은 문제: native-like보다 먼 후보의 높은 점수, polar-H LJ와 directional H-bond의 균형,
  receptor relaxation 비용 처리, pose별 최적화 비교, 단일 표적 일반화.

## 2. 사전등록 가설 (우선순위)

| ID | 가설 | 1차 지표 | 기각 기준 |
| --- | --- | --- | --- |
| H1 | Polar-H LJ/directional H-bond 분리 모델이 R7 다중 표적에서 Top-1/Top-5를 개선 | Top-1/Top-5 macro (RMSD ≤ 2.0 Å) | 개선 0 또는 악화 (동일 모집단·동일 context) |
| H2 | Receptor deformation/상대 에너지 항 추가가 비물리적 근거리 점수 우위를 감소 | inversion rate, score–RMSD rank 상관 | inversion rate 악화 또는 분모 구성 불가 |
| H3 | Joint H relaxation이 heavy relaxation 대비 ranking 안정성 개선 | candidate 순위 역전률, RMSD 무변화(±0.1 Å) | 원본 대비 열화 |

## 3. 실험 단위·통제

- 표적: R7 독립 다중 표적(개발 6YQW와 독립; KC SF 5표적 포함 여부는 R7 모집단 확정 후).
- 통제: 동일 receptor/context/config/후보 집합; scorer만 변경; 분모 동일; 원본·successor 쌍 비교.
- 사전 지정 지표: Top-1/Top-5 · docking RMSD · inversion rate · 실패율 · 후보 보존율 · 비용.
- 사후 기준 완화·분모 축소·성공 표적 선별 금지. 적격률 자체를 결과로 보고.
- 비용: 표적별 호출 수·wall-clock 별도 회계, 승인 예산 내에서만.

## 4. 승인·중단 경계

- R8 구현·실험: R7 다중 표적 검증 완료 및 별도 승인 후. 현재 HOLD.
- NativeScorerV1 호출·실험 실행: 별도 승인.
- production 기본 활성화: 별도 승인.
- 중단: 분모/해시/계약 불일치, 예산 초과, 승인 범위 초과 시 즉시.

## 5. 현재 상태

설계만 완료. 기존 `R8-EXPERIMENT-DESIGN.md`·`R8-DEVELOPMENT-REQUIREMENTS.md`를 대체하지 않고
사전등록 기준을 추가한다.
