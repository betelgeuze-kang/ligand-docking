# R7-1C 검색 경로 ↔ 기존 scoring 경로 연결점 검토 (MAIN, 정적)

목적: R7-1C 검색 경로 준비에서 기존 production scoring 경로와 새 external successor 경로가
어디서 만나야 하는지, 최소 변경 지점을 정리한다. 실제 실행·제품 승격 없음.

## 1. 기존 검색 경로 구조 (boswen/engine/pipeline.py, Wave 2 조사 기준)

| 분석/인터페이스 | 위치 | 역할 |
| --- | --- | --- |
| `ProteinRefinementProfile` | pipeline.py:531 | receptor refinement 정책 |
| `DockingRequest` | pipeline.py:871 | 요청 계약 |
| `PreparedInputs` | pipeline.py:961 | 준비된 receptor/ligand 입력 identity |
| `SearchPlan` | pipeline.py:970 | 검색 계획 |
| protocol 인터페이스 | pipeline.py:1081-1163 | search/score/rescore 단계 계약 |
| default providers | pipeline.py:1164-1324 | 실제 단계 조립 |
| `CandidateEvidenceV1` | pipeline.py:1343 | 후보별 원본 증거(제안·점수·selection) |
| `DockingPipelineResultV1` | pipeline.py:1585 | 봉인된 결과 + receipt_sha256(64hex) |
| recorder | pipeline.py:2128 | 영수증/결과 기록 |
| `run` / `_run` | pipeline.py:2750 / 2769 | 검색 실행 진입 |

## 2. 새 경로 (R7-SF, Wave 2/3)

- `external_pose_adapter.py` — 외부 pose 좌표를 `DockingProposal`로 변환.
- `external_scoring_context.py` — 표적별 공통 receptor/pocket/reference/charge context registry.
- `external_scoring_batch.py` — 후보 batch 채점, 실패 회계, 비용.
- `successor_score_record.py` — successor별 NOT_SCORED/SCORED 증거, 원점수 상속 금지.
- `external_scorer_connector.py` — ChemistryPoseScorerV1 인터페이스 결속·호출 차단·dry-run.
- (Wave 3, Agent B) `external_scoring_runner.py` — 승인 artifact 요구 실행 진입점.

## 3. 연결 지점 (R7-1C 착수 시 적용할 계약)

1. **후보 유입**: 검색 1회 산출 후보(proposal/좌표)를 `SearchCoordinateEvidence`로 보존,
   `CandidateEvidenceV1`(candidate_id/proposal_index/search_row_sha256/result_proposal_fingerprint_sha256/score_binary64_hex)
   및 `DockingPipelineResultV1.receipt_sha256`(64hex)로 교차 검증.
2. **context**: `external_scoring_context` registry에서 표적별 단일 context를 확보 —
   receptor/pocket/reference/charge/scorer config를 후보별로 만들지 않는다.
3. **채점 진입**: `external_scoring_runner`는 승인 artifact가 있을 때만 호출 경계를 연다.
   기존 `ChemistryPoseScorerV1`을 그대로 사용하며 가중치·모델은 변경하지 않는다.
4. **원본·successor 비교**: successor는 `NOT_SCORED`에서 출발, 원본 점수 상속 금지.
   동일 context/config/batch에서 원본과 successor를 쌍으로 채점한다.
5. **영수증**: 결과는 기존 sealed result를 확장하지 않고 별도 successor receipt/ledger로 기록.
   `DockingPipelineResultV1` schema 변경은 별도 승인 전까지 HOLD.

## 4. 최소 변경 지점 요약

- 기존 sealed result/`CandidateEvidenceV1`/receipt 형식 변경: 없음.
- 검색 단계에서 필요한 것: 원본 proposal 좌표·fingerprint·score의 별도 전달 객체(이미 설계됨).
- scoring 단계에서 필요한 것: 승인 artifact + 공통 context + 단일 사용 ledger.
- 소유권: `external_scoring_runner.py`·`external_scoring_context.py` = Agent B;
  `search_coordinate_evidence.py`·`pipeline_joint_hydrogen.py` = Agent A/기존.

## 5. 상태

설계 검토만 수행, 구현·실행 없음. 실제 검색·채점 연결은 R7-1C 별도 승인 후 진행.
