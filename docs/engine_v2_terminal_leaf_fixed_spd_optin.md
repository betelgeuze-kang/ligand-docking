# 선택형 terminal-leaf 기하와 fixed-SPD 최적화

클라우드 인계의 두 검토된 프로토타입을 명시적으로 import하는 Python 컴포넌트로 옮겼다. 기존 reference constrained minimizer, 제품 CLI, 도킹 실행 경로와 기본값에는 연결하지 않았다. 실제 분자 evaluator, 주기계 PME 및 제품 설치를 검증한 변경이 아니다.

`betelgeuze_engine_v2.physics.terminal_leaf_chart`는 원본 chart 소스와 바이트가 같다. `fixed_spd_constrained_minimization`은 클라우드 절대경로·동적 로딩을 상대 패키지 import로 바꿨다. 두 모듈이 같은 Chart/Units 클래스를 쓰며, 검토된 chart 해시 검사와 현재 optimizer 소스 해시를 checkpoint identity에 유지한다. 원래 클라우드 optimizer와 소스 해시가 달라 예전 checkpoint를 자동으로 가져오지 않는다. 원본 인계 자료는 변경하지 않았다.

지원 범위는 최대 256개 점의 명시적 `(free parent, unique leaf, length)` 제약, 독립 별 모양 제약과 무제약 점, 고정 반구 좌표계, 고정 reference RMS whitening 또는 whitening 없음이다. `nm, kJ/mol` 또는 `angstrom, kcal/mol` 단위를 명시해야 하며 자동 단위 변환은 없다. 제약 그래프 밖의 화학적 말단 여부는 호출자가 확인해야 한다. 고리·연쇄 제약, 고정 원자, 주기 최소 이미지, recentering은 지원하지 않는다.

최적화 입력 M은 **Hessian convention**의 고정 SPD 행렬이며 방향은 `-solve(M, gradient)`다. callback은 입력 좌표와 같은 단위계에서 **전체 목적함수 에너지와 투영 전 전체 Cartesian raw force**를 반환해야 한다. gradient는 `J.T @ (-raw_force)`이고 수렴은 Euclidean 접선력의 원자별 norm 최댓값으로 판단한다. raw force는 별도 보존한다. 정상 방향의 잔류 raw force가 큰 접선 수렴을 기존 무제약 raw-force 수렴으로 표시해서는 안 된다. 거리 제약을 스프링으로 대체하지 않는다.

기존 `reference_constrained_minimization._evaluate`는 접선력을 반환하므로 그대로 callback에 연결할 수 없다. 기존 `evaluation_count`는 투영·변위 거절을 포함하고 재시작 평가를 누계에 반영하는 방식도 다르다. 이 컴포넌트의 `calls`는 callback 직전 예약하며 실패한 callback 및 기본 fresh restart verification을 포함한다. 기하 거절은 `geometry_rejections`로 따로 센다. 두 분모를 같은 E/F 비용으로 비교하지 않는다. `Config.max_backtracks`는 최초 후보를 포함한 최대 line-search 시도 수이며 기하 거절도 이 수를 사용한다. cpu_refinement_v1_3의 '초기 + 추가 backtracks' 정의와 다르다.

실제 Cartesian 변위 상한, Armijo 및 실제 에너지 감소, 평가/채택 상한을 적용한다. 기본 재시작은 동일 총예산 안의 새 callback으로 에너지·힘을 정확 비교한다. 명시적 `trusted_cache`는 `caller_trusted_unverified`다. 체크섬과 이벤트 기록은 실행 인증이나 영속 트랜잭션 저널이 아니며, callback의 전체 에너지/힘 및 identity 진실성은 호출자의 책임이다. adaptive BFGS/L-BFGS, stochastic evaluator tolerance, 물리 evaluator 어댑터는 미구현이다.

다음은 합성 숫자 예제다. 실제 분자 실행은 별도 입력·모델·원자 대응·단위·예산 계약이 필요하다.

```python
import numpy as np
from betelgeuze_engine_v2.physics.terminal_leaf_chart import TerminalLeafChart, Units
from betelgeuze_engine_v2.physics.fixed_spd_constrained_minimization import Config, ConstrainedDescent

chart = TerminalLeafChart([[0., 0., 0.]], [], units=Units('nm', 'kJ/mol'))
target = np.array([[0.02, 0., 0.]])
def objective(x):
    delta = x - target
    return float(np.sum(delta**2) / 2), -delta

solver = ConstrainedDescent(
    chart, objective, objective_identity='synthetic-quadratic-v1',
    M=np.eye(chart.dimension),
    config=Config(max_evaluations=161, max_accepted=40,
                  force_tolerance=0.001, max_atom_step=0.05),
)
status = solver.run()
```

이식한 합성 시험은 chart 110개, optimizer 111개이며 package import/소스 identity 경계 시험 4개를 추가했다. 독립 검토에서 import보다 해시 검사가 뒤에 오는 이식 순서를 수정했고, 변경된 chart 파일을 실행 전에 거부하는 회귀를 포함한다. 48점/20제약 연구 chart와의 수학적 비교에는 합성 좌표와 저장소의 geometry-only fixture를 사용한다. 모든 분자 수렴·검산·복원 수치는 인계된 기존 관측이고 이번 시험에서 새 물리 E/F를 실행하지 않는다. 로컬 시험 결과와 인계 범위는 `artifacts/ligand-cpu-recovery-followup-20261013/cloud-handoff-integration-01/`에 보존한다.
