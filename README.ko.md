# Betelgeuze | 분자 도킹

[English](README.md) · [빠른 시작](docs/QUICKSTART.md) · [벤치마크](BENCHMARK_CARD.md) · [변경 이력](CHANGELOG.md)

**v0.13.0-beta · 공개 베타** — 단백질의 지정한 결합 부위에서 리간드 포즈를 생성하고, 순위를 매겨 구조를 확인할 수 있습니다. 기본 CPU 설정(`v2+ils+r35`)은 Rust 반복 국소 탐색과 물리 기반 점수 계산, R3.5-MC-B0 신경망 잔차 모델을 결합합니다. CPU 추론에는 GPU와 PyTorch가 필요하지 않습니다.

> **연구용입니다.** 점수는 포즈 순위를 정하는 데 사용합니다. 실험 결합 친화도와 결합 자유에너지 예측, 독립 표적에 대한 성능은 검증되지 않았습니다. [#656까지 main에 반영된](https://github.com/betelgeuze-kang/ligand-docking/pull/656) 최근 작업은 평가 데이터 감사입니다. 배포 모델과 가중치는 그대로입니다.

## 현재 사용할 수 있는 기능

| 작업 | 사용 경로 | 범위 |
|---|---|---|
| 입력 준비 및 도킹 | `betelgeuze prepare`, `betelgeuze dock` | PDB 수용체와 SDF 리간드 또는 SMILES를 받습니다. SMILES의 양성자화 상태는 경험 규칙으로 추정합니다. |
| 결과 확인 | `top_poses.sdf`, `betelgeuze report`, [3D 뷰어](viewer/index.html) | 좌표와 점수를 검토합니다. 화학적 유효성만으로 포즈 정확도를 판단할 수 없습니다. |
| 작업 제출 및 가상 스크리닝 | `api.commercial_app`, [REST 예제](docs/QUICKSTART.md) | 일반 배치는 최대 100개입니다. `vs_streaming=true`로 요청당 최대 5,000개, 체크포인트 v2 및 `vs_hits.csv` 출력을 사용합니다. |
| 대안 모델로 재채점 | `--rescorer-model r4` | R4-PoseVS 가중치가 필요합니다. `predicted_pKd`와 `vs_rank_score`는 보정되지 않은 연구용 출력입니다. |

[Phase A 테스트](benchmarks/docking_search_v2/evidence/step10_waveC_integrated_phaseA_scorecard.md)는 작업 중단, 워커·서버 재시작과 상태 손상을 다룹니다. API 상한은 요청을 받을 때 적용합니다. GPU에서 5,000개 전체를 처리하는 장시간 실행과 반복 배치 부하 시험은 미실시 상태입니다.

## CPU에서 처음 실행하기

Linux x86-64 환경의 저장소 루트에서 Docker로 [CPU 이미지](Dockerfile.product)를 빌드합니다. 이 과정에서 Rust 네이티브 확장을 빌드하고 CLI를 함께 설치합니다. Python 환경에서는 [설치 안내](docs/QUICKSTART.md)를 따르고 네이티브 확장 사용 가능 여부를 확인하세요.

```bash
docker build -f Dockerfile.product -t betelgeuze:cpu .
docker run --rm betelgeuze:cpu betelgeuze doctor --json
```

`runtime_capabilities.rust_native_cpu.available` 값이 `true`인지 확인하세요. API 프로세스가 정상이어도 네이티브 엔진이 준비되지 않았을 수 있습니다. 아래 예제는 작은 테스트 입력과 제한된 탐색 설정으로 파일 출력을 확인합니다.

```bash
mkdir -p out
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD/tests/fixtures/prepared_peptide_v1:/inputs:ro" \
  -v "$PWD/out:/out" betelgeuze:cpu \
  betelgeuze dock --receptor /inputs/asg_heavy.pdb \
  --ligand /inputs/ethanol_explicit.sdf --out-dir /out \
  --pocket '{"center":[0,0,0],"size":[12,12,12]}' \
  --top-k 2 --conformers 2 \
  --ils-exhaustiveness 1 --ils-n-polish 2 --ils-thread-count 1
test -s out/top_poses.sdf
```

JSON의 `status=ok`와 비어 있지 않은 `out/top_poses.sdf`를 확인하세요. 실제 분석에서는 두 입력을 교체하고 수용체 좌표계에 맞춰 포켓 중심과 크기를 Å 단위로 지정하세요. 예제에서 탐색량을 줄이기 위해 넣은 옵션은 일반 실행에서 제거하세요.

## 벤치마크 해석

**통합 결과에서 smina 대비 통계적 우위는 확인되지 않았습니다.** [Stage 1.5 재평가](benchmarks/docking_search_v2/evidence/step11_stage1_5_r35_overlap_summary.md)는 평가 구조의 결합 체인을 R3.5 학습 복합체 4,269건과 대조했습니다. 아래 표는 결합 체인 중복이 검출되지 않은 `BB_OVERLAP_NOT_DETECTED` 집단만 집계합니다. 체인 역할 미확인 건은 별도로 분류했습니다. 이 검사만으로 결합 부위·스캐폴드의 유사성이나 모델 선택의 영향을 배제할 수 없습니다.

Top-1 성공은 첫 번째 포즈가 PoseBusters 검사를 통과하고 RMSD ≤ 2.0 Å를 만족하는 경우입니다. 각 행은 동일 사례의 두 결과를 양측 정확 McNemar 검정으로 비교합니다. 행 사이에 중복 사례가 있습니다.

| 평가군 | R3.5-MC-B0 | smina --cpu 4 | 차이 | p |
|---|---:|---:|---:|---:|
| Drug-like | 166/269 (61.71%) | 158/269 (58.74%) | +2.97%p | 0.403 |
| 4개 평가군 전체 | 186/356 (52.25%) | 177/356 (49.72%) | +2.53%p | 0.374 |
| PB-Unseen-100 | 27/56 (48.21%) | 27/56 (48.21%) | 0.00%p | 1.000 |
| Sealed-R4-Drug | 40/77 (51.95%) | 30/77 (38.96%) | +12.99%p | 0.0213 |

PB-Unseen-100의 우위 주장은 철회했습니다. Sealed-R4-Drug는 과거 데이터를 다시 평가한 결과입니다. 사후 분석에서 관찰한 차이는 탐색적 결과입니다(5개 평가군 보정 p = 0.10635).

[중복 분류 전 기록](BENCHMARK_CARD.md)에서 약물 유사 화합물 N=398은 253/398 (63.6%), 전체 N=485는 273/485 (56.3%)였습니다. 약물 유사 집합에서는 Source C 단편 87건을 제외했습니다. CASF-85에서는 45/85 (52.9%)로 smina의 47/85 (55.3%)보다 낮았습니다(−2.4%p). 이 비교로 상용 소프트웨어와의 동등성을 판단할 수 없습니다.

## Step 11 · 평가 데이터와 남은 과제

| main에 반영된 근거 | 현재 판정 |
|---|---|
| [G4 · BindingDB 감사](benchmarks/docking_search_v2/evidence/step11_stage1_4_w1_g4_full_ccby_audit.md) | **BLOCKED.** CC BY 전체 감사에서 엄격한 Tier A 독립 평가군으로 배정될 그룹은 Kd 0개, Ki 2개로 추산돼 기준 200개에 미달했습니다. 3D 결합 부위 확인도 미완료입니다. |
| [학습 데이터 감사](benchmarks/docking_search_v2/evidence/step11_stage2_protocol_v2_summary.md) | 제안된 P5b 필터를 적용하면 4,269건 중 3,413건이 남습니다. 스캐폴드와 국소 도메인 유사성이 남아 있습니다. 누수 없음 인증과 R4.1 재학습은 진행하지 않았습니다. |
| [G6 · Sealed-R5 프로토콜 초안](docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md) | **BLOCKED.** 독립 결합 체인 군집당 복합체 1개를 선정합니다. 최소 100개, 목표 150개 군집입니다. 수량만으로 봉인을 승인할 수 없습니다. 봉인된 R5 평가 결과는 없습니다. |
| [Stage 2.1 · 기간 확장](benchmarks/docking_search_v2/evidence/step11_stage2_1_option_a.md) | 2015년부터 2026년 12월 23일 공개분까지 검색해 1,801건을 예비 군집 479개로 분류했습니다. 구조 검토 후보이며, 예상 수율과 실제 적격 군집 수는 구별해야 합니다. |

**main 반영 전 검토 사항입니다.** 구조 검사, 결합 체인 귀속, 후보 노출 이력을 검토 중입니다. 서열 비교 범위를 넓히면서 초기 검사에서 놓친 일치 쌍을 발견했습니다. 예비 집계 101개와 이를 바탕으로 한 추정치로 최소 기준 충족을 주장할 수 없습니다. 과거 연도 추가 후보도 별도 검증이 필요합니다.

`claim_safe=False` · `calibrated=False` · `scientifically_validated=False` · `scientific_validity_green=False` · `product_qualified=False`

## 실행 환경과 개발 참고 자료

- **CPU와 GPU.** [패키지 의존성](requirements-package.txt)에서 PyTorch를 [requirements-torch.txt](requirements-torch.txt)로 분리했습니다. 선택 기능인 `hip_batch` 채점기(`hip_affinity_provider`, `hip_safe` / `hip_fast`, `BG_ENABLE_HIP=ON`)는 격자 점수 계산만 일괄 처리합니다. 사용할 수 없으면 CPU로 자동 전환하지 않고 중단합니다. 하드웨어와 커널별 범위는 [ROCm 지원 표](docs/ROCM_SUPPORT_MATRIX.md)를 참고하세요.
- **실험 옵션.** [v0.7.0-beta 이력](CHANGELOG.md)의 `guided_seeds`와 `post_relax`는 기본적으로 꺼져 있습니다. GBSA 근삿값은 보정되지 않았습니다. 금속 배위, 물 분자 네트워크, 보조인자는 사례별 검토가 필요합니다.
- **운영.** [API 이미지](Dockerfile.product)의 기본 설정에서는 인증이 꺼져 있습니다. 로컬 외부로 공개하기 전에 인증을 설정하세요. 복구 절차와 결과 파일은 [운영 안내서](docs/OPERATIONS_RUNBOOK.md)를 참고하세요.
- **독립 Engine v2.** 별도 패키지 `betelgeuze-engine-v2`의 [개발 상태](docs/engine_v2_status.md)와 [API 정책](docs/engine_v2_public_api.md)을 확인하세요. 단거리 기하 계산의 조건부 제한 차수 `O(N)`은 밀도·절단 거리·용량 등이 고정된 경우에 적용됩니다. 전체 실행 시간의 선형 확장성은 입증되지 않았습니다. 과거 300건은 개발 과정에서 오염된 데이터입니다. 신규 홀드아웃 128건은 아직 평가하지 않았습니다. 현재 사용하는 리파이너는 v7입니다. 제품 승격과 검증 완료에 대한 대외 발표는 허용되지 않습니다.
