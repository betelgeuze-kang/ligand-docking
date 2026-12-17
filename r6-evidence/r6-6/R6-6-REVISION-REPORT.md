# R6-6 REVISION REPORT — canonical successor 계약 · selector lineage · opt-in 배선

작성 2026-12-14 · 브랜치 `r6-product-improvements` · 기준 커밋 `b1ed53c56`

## 1. 심의 반영 요약

| 심의 요구 | 상태 | 증거 |
| --- | --- | --- |
| successor canonical `<f8` 재계산 | 반영 | `coordinate_digest.py` + `SuccessorPoseScoringInput.__post_init__` |
| identity 키 9→8 정정 | 반영 | `SUCCESSOR_IDENTITY_KEYS` 8개, `selection_sha256`은 별도 필드 |
| selection provenance | 반영 | `SELECTOR_RECEIPT` / `EXPLICIT_MOBILE_INDICES` |
| `selection_sha256=None` 규칙 | 반영 | selector는 digest 필수, explicit만 None 허용 |
| 변조·identity 불일치 거절 | 반영 | 좌표 digest·topology·selection 정합성 검사 + 신규 테스트 |
| 기본 disabled 파이프라인 연결 | 반영(별도 진입점) | `joint_hydrogen_post_search.py`, disabled → `None` |
| 원본·successor 결속 | 반영 | `source_receipt_sha256`, `relaxation_receipt_sha256`, topology digest |
| R7-0 설계 | 반영 | `docs/r6/R7-0-MULTI-TARGET-VALIDATION-PLAN.md` |

## 2. 계약 변경

- `SuccessorPoseScoringInput`은 successor ligand/receptor 좌표에서 canonical digest를
  **직접 재계산**해 기록값과 대조한다. 어긋나면 생성이 거절된다.
- `successor_context_identity`는 정확히 8키(`source/successor receptor`,
  `successor ligand`, `selection_sha256`, `stage_receipt_sha256`, `relaxation_contract`,
  `receptor_atom_count`, `successor_scope`)를 요구한다.
- `selection_provenance`가 `selector_receipt`이면 실제 selector digest를 요구하고,
  `explicit_mobile_indices`이면 `selection_sha256=None`만 허용한다. 임의 digest·빈 문자열은
  거절한다.
- `relaxation_receipt_sha256`는 `sha256:<hex>` 형식이며 stage receipt payload에서 계산한다.
- topology digest(`topology-digest/1.0.0`)는 atomic numbers + canonical bond pairs로 계산한다.

## 3. opt-in 배선 (production 기본 경로 불변)

- `pipeline.py`는 **한 줄도 수정하지 않았다** (SHA `91f0cc3f…`는 R6-3 기준과 동일).
- `joint_hydrogen_post_search.apply_joint_hydrogen_post_search()`는
  `config.policy == "disabled"`(기본)이면 `None`을 반환하고 아무것도 만지지 않는다.
- 활성화 시에도 원본 결과는 변형하지 않고 successor는 별도 객체로만 반환한다.
- search pose/score가 제공되지 않거나 sealed result에 결속되지 않으면
  `JointHydrogenPostSearchUnavailable`로 **명시 거절**한다.

## 4. 회귀 검증

- union: **178 passed, 0 failed** (`r6-evidence/r6-6/regression.log`)
- ruff: 변경 파일 전체 clean
- 신규/보강 테스트: `test_engine_v2_r6_6_revision.py` 8건, `test_engine_v2_r6_6_cross_path.py`
  3건, adapter/rev2 보강.

## 5. 미승인·HOLD 유지

- 생산 기본 활성화, R7-1/R7-2/R8 실행, 실제 분자 실행·채점·도킹, 커밋·병합·푸시.
- NativeScorerV1 누적 104 유지. 본 라운드에서 evaluator를 호출하지 않았다.

## 6. 남은 한계 (명시)

- `joint_hydrogen_post_search`는 caller가 search coordinates를 넘겨야 한다. sealed
  `DockingPipelineResultV1`만으로는 좌표를 복원할 수 없으므로, 좌표 미제공 시 명시 거절한다.
- R7-0 후보 표적 목록은 아직 비어 있으며 R7-1 착수 시 잠근다.

---

# R6-6 REV2 — 생산 receipt 결속 (2026-12-14)

심의의 P0/P1 지적(생산 receipt 형식 거절, 원본 proposal·좌표·score 결속 부재, selector
provenance 자기생성)에 대한 보정. `pipeline.py`와 sealed result schema는 여전히
**수정하지 않았다**(SHA `91f0cc3f…` 동일).

## 1. P0-1 — 생산 receipt 형식

- 실제 `DockingPipelineResultV1.receipt_sha256`는 **64자리 lowercase hex**(접두어 없음)이며
  `pipeline.py:2022`에서 `_sha256(projection)`으로 만들어진다.
- `coordinate_digest.normalize_sha256()`을 경계 변환기로 추가: raw 64-hex → `sha256:<hex>`,
  기존 접두어는 보존, 그 외(64-hex 아님/대문자/unknown 접두어)는 `ValueError`.
- `SuccessorPoseScoringInput`과 `apply_joint_hydrogen_policy(..., source_receipt_sha256=)`는
  이 변환기를 통과한 형식만 받는다. 접두어 검사만 하는 느슨한 검증은 제거했다.
- 실제 `DockingPipeline().run()`으로 생성한 result의 receipt가 경계를 통과하고, 위조 좌표는
  거절되는 통합 테스트를 `test_engine_v2_standalone_pipeline_core.py`에 추가했다.

## 2. P0-2 — 원본 proposal·좌표·score 결속

신규 `betelgeuze_engine_v2/docking/search_coordinate_evidence.py`:

- `SearchCoordinateEvidenceV1`: result_receipt_sha256, candidate_id, proposal_index,
  search_row_sha256, source/result_proposal_fingerprint_sha256, coordinates, score.
- `verify_search_coordinates(result, carriers)`가 `CandidateEvidenceV1`와 대조:
  receipt(다른 run → 거절), status success·selection_eligible, proposal_index,
  search_row_sha256, proposal fingerprints, `score_binary64_hex`,
  **`refinement_receipt["post_coordinates_sha256"]` = `coordinate_fingerprint(carrier.coordinates)`**.
- 증거 부족(후보 없음/refinement digest 없음)은 `SearchCoordinateUnavailable`,
  모순(candidate ID 교체, 좌표·score·proposal 변조)은 `SearchCoordinateBindingError`.
- `joint_hydrogen_post_search`(contract `joint-hydrogen-post-search/2.0.0`)는 검증된
  carrier만 받아 정책을 호출하고, **모든 successor에 검증된 source receipt를 기록**한다.

## 3. P1 — selector provenance

- `selection_provenance_for(explicit, selector_receipt)`:
  explicit indices → `explicit_mobile_indices`, 실제 selector receipt → `selector_receipt`,
  둘 다 없음 → `unverified_mobile_indices` (selector 실행을 주장하지 않음).
- refined-search 경로는 outcome이 이미 가진 `source_receipt_sha256`을 사용하고,
  외부 인자와 불일치하면 `JointHydrogenAdapterError`로 거절, 둘 다 없으면 거절.
- identity 설명 정정: `selection_sha256`은 별도 필드이면서 8키
  `successor_context_identity` 내부에도 기록된다(설계상 의도된 중복).

## 4. 검증

- union: **186 passed, 0 failed** — conformer_policy, hydrogen_geometry,
  joint_hydrogen_relaxation, joint_relaxation_stage, joint_hydrogen_refined_search,
  rev2_joint_pocket_hydrogens, r6_4_pipeline_adapter, r6_4_rev2, r6_5_cli,
  r6_6_revision, r6_6_rev2, r6_6_cross_path, conformer_ensemble_stage3,
  fixed_source_bound_conformer_profile, docking_pose_metrics, polar_hydrogen_model,
  standalone_pipeline_core.
- ruff: 변경 파일 clean.
- 미승인 유지: 생산 기본 활성화, 실제 분자 실행·채점, R7-1, 커밋·병합·푸시.

## 5. 남은 한계

- search coordinates는 caller가 원본 proposal에서 보존해 전달해야 한다(sealed result에는
  좌표가 없다). 미전달 시 명시 거절하며 추정하지 않는다.
- scorer/solver/core 미중복: 이 경로는 좌표를 복사·검증하고 successor만 만들며 점수를
  계산하지 않는다(`NOT_SCORED`).
