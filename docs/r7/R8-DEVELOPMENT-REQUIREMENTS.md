# R8 개발 요구사항 초안 (MAIN, 설계만)

R8은 scoring model 변경을 다루는 단계다. 실제 모델 변경·벤치마크·분자 실행은 별도 승인 전까지 HOLD.
R7 다중 표적 검증의 결과(순위 오류, polar-H LJ/방향성 H-bond 균형, receptor relaxation 비용)를 입력으로 받는다.

## 후보 개선 영역 (우선순위)

1. **Polar-H / 방향성 상호작용 모델** — polar-H LJ와 방향성 hydrogen bond 균형. 후보 모델은
   R7 독립 표적 검증을 전제로 하며, 6YQW 단일 표적 관측을 일반화하지 않는다.
2. **Receptor deformation·상대 에너지** — receptor relaxation 비용의 처리, 후보별 비교 공정성.
3. **Scoring 진단** — pair-level vdW/H-bond/internal strain 추적을 회귀 테스트와 함께 유지.
4. **후보 순위·에너지 모델** — native-like 구조와 점수 상관 분석, inversion rate 개선.

## 요구사항

- 기존 scorer 계약(`NativeScorerV1`, proposal 검증, fingerprint)을 깨지 않는 opt-in 경로로 구현한다.
- 동일 표적 공통 context를 강제하고, 후보별 context 변경은 fail-closed로 거절한다.
- 가중치·기본 production 설정 변경은 R8 심의 승인 후에만 한다.
- 모든 변경은 R7 다중 표적 회귀(Top-1/Top-5, RMSD, inversion rate, 실패 분모)를 통과해야 한다.
- 단일 표적(6YQW) 결과를 일반화 근거로 사용하지 않는다.

## 선행 조건

- R7-1B REV6 계약 확정 및 실행 승인
- R7-SF 외부 후보 scoring 경로의 synthetic 검증 완료
- R7 다중 표적 평가 인프라(Agent C 지표·분모 도구) 검증
- R7-1C 검색 경로와의 비교 계약 확정

## 미승인 경계

실제 채점, 최소화, 도킹, production 활성화, 커밋·병합·푸시는 별도 승인 전까지 수행하지 않는다.
