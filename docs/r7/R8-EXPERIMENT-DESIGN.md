# R8 Polar-H / Scoring 모델 변경 실험 설계 (정적 설계만)

상태: 설계 문서만. 모델 변경 구현·실험·채점·도킹 실행 없음. R7 다중 표적 검증 결과를 입력으로 받는다.
단일 표적(6YQW) 관측을 일반화 근거로 사용하지 않는다.

## 1. 가설 (우선순위)

- **H1 Polar-H LJ/H-bond 균형**: polar-H vdW 항과 방향성 hydrogen bond 항의 상대 가중이 ranking
  inversion을 줄인다. 후보: (a) polar-H LJ 약화, (b) 방향성 H-bond 항 추가/강화, (c) 각도 의존성.
- **H2 Receptor deformation 비용**: receptor relaxation 비용을 후보별 비교에서 공정하게 처리
  (공통 context + 후보별 deformation 분리 보고)하면 native-like 후보 순위가 개선된다.
- **H3 Pair-level 진단**: vdW/H-bond/internal strain의 pair-level 분해가 inversion 원인을 설명한다.
- **H4 상대 에너지**: 절대 점수 대신 표적 내 상대 순위/에너지 모델이 cross-target 일반화에 유리하다.

## 2. 실험 단위·통제

- 평가 표적: R7에서 동결된 다중 표적 집합, 개발/평가 분리. 평가 표적은 튜닝에 사용 금지.
- 동일 후보 집합·동일 분모로 base(현재 scorer) vs candidate variant 비교.
- 통제: 공통 receptor/pocket/reference/charge/context, 동일 seed·예산·proposal 세트.
- 지표: Top-1/Top-5, docking RMSD, inversion rate, macro/micro 평균, 실패 분모, scorer 호출 비용.
- 절차: R7 기준선 재현 → 단일 변인 변경 → 다중 표적 → ablation → 홀드아웃 표적.

## 3. 승인 경계

- R8 구현·실험 실행·scorer 가중치 변경·production 활성화는 별도 승인 전까지 HOLD.
- NativeScorerV1 실제 호출은 R7 다중 표적 검증 승인과 함께 재심의.
