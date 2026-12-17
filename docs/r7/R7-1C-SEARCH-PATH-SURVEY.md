# R7-1C 실제 docking search 경로 정적 조사 (MAIN, Wave 2)

상태: 정적 소스 조사만 수행. 실제 검색·채점·최소화·도킹 실행 없음. 누적 evaluator 104회.

## 1. 진입점·계약 계층

`betelgeuze_engine_v2/docking/pipeline.py`:
- `DockingPipelineProfileV1` (:531) — 프로필, `receipt_sha256`/`to_dict`.
- `SyntheticD0FixtureAdmissionV1` (:643) — synthetic D0 admission, request에 결속.
- `DockingPipelineRequestV1` (:871) — `_assert_fixture_admission`, `request_sha256`.
- `PreparedDockingInputsV1` (:961), `ProposalGenerationPlanV1` (:970).
- Provider/Protocol 계층 (:1081–1163): `InputPreparer`, `ConformerProvider`, `ProposalGenerator`,
  `GeometricAdmission`, `ScorerProvider`, `RefinerProvider`, `ValidityEvaluator`, `Ranker`.
- 기본 구현: `CanonicalPreparedInputPreparer` (:1164), `RetainedSourceConformerProvider` (:1204),
  `CurrentV7ProposalGenerator` (:1219), `PassThroughGeometricAdmission` (:1246),
  `CurrentScorerV1Provider` (:1255), `CurrentV7RefinerProvider` (:1274),
  `EmbeddedElementAwareValidityEvaluator` (:1293), `EmbeddedStableScoreRanker` (:1307).
- 증거 객체: `CandidateEvidenceV1` (:1343), `DockingPipelineResultV1` (:1585),
  `_CanonicalPipelineEvidenceRecorder` (:2128), `_PipelineRecordCapability` (:2040).
- 실행: `DockingPipeline.run` (:2750) / `run_with_coordinate_carrier` (:2753) / `_run` (:2769).

## 2. _run 경로 요약 (코드 읽기 기준)

1. request exact 타입·fixture admission·request_sha256 교차 검증 (:2780-2788).
2. component contract 검증 (`_assert_component_contracts`, :2687) 후 input preparer (:2790).
3. `PreparedDockingInputsV1` request 결속 확인, optional coordinate carrier 검증 (:2796-2806).
4. conformer provider bind → receipt digest (:2808).
5. `build_element_aware_authenticated_known_pocket_docking_problem`로 authority 구성 (:2812).
6. `DockingBudget` 구성 (:2820), proposal generator `plan` (:2830), plan receipt 교차 검증 (:2836+).
7. 이후 검색·scoring·refinement·validity·ranking 단계가 provider 계약을 통해 진행되며
   `_CanonicalPipelineEvidenceRecorder`가 sealed result/receipt를 생성한다.

## 3. R7-1C용 계약 포인트 (향후 실제 검색 시)

- authenticated search의 `CandidateEvidenceV1`가 제공하는 필드: candidate/proposal, search row sha,
  result proposal fingerprint, score binary64 hex, selection eligibility (Wave 1 검토에서 확인).
- `run_with_coordinate_carrier`는 opt-in이며 `run()` 결과 receipt는 carrier 유무와 무관하게 동일
  (docstring 근거). R7-1C의 원본 좌표 보존은 이 carrier + `RefinementCoordinateCarrier` 경로 사용 예정.
- joint hydrogen stage는 `pipeline_joint_hydrogen.py` opt-in adapter 경로로만 연결되어 있으며
  production 기본 경로는 비활성 (기존 보고 기준).
- 실제 실행 전 결정 필요: 표적별 검색 예산·분모, scorer 호출 회계, coordinate carrier 수신 스키마,
  synthetic D0 admission 의존성(synthetic fixture 없이는 pipeline request 생성 불가).

## 4. HOLD

실제 docking search, NativeScorerV1 호출, 최소화, production 활성화, R7-1C 실행은 별도 승인 전까지
수행하지 않는다.
