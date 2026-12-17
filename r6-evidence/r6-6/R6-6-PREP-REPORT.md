# R6-6 prep — 두 opt-in 진입점의 동일 계약 대조

- 근거: `.worktrees/r6` (커밋 없음), 2026-12-14
- 승인 범위: 소스 수정·synthetic 테스트·packaging guard·ruff. 생산 기본 경로·실제 scoring·R7 미실행
- 이 보고서는 R6-6 심의용 준비물이며, 생산 활성화 판정이 아닙니다

## 1. 두 진입점

| 진입점 | 함수 | 호출 형태 |
|---|---|---|
| A. adapter | `apply_joint_hydrogen_policy(poses, scores, receptor_*, config)` | 좌표·점수·수용체를 직접 받음 |
| B. refined-search | `relax_refined_poses_with_pocket_hydrogens(result, ...)` → `successors_from_refined_search(outcome, scores, ...)` | 에너지 정련 검색 결과 객체를 받음 |

## 2. successor 계약 대조

동일 수용체·동일 pocket 선택·동일 ligand 좌표·동일 `JointRelaxationConfig(max_steps=200)`로 각 진입점을 실행하고 비교했습니다 (테스트: `tests/unit/test_engine_v2_r6_6_cross_path.py`).

| 항목 | A. adapter | B. refined-search | 판정 |
|---|---|---|---|
| `score_status` | `NOT_SCORED` | `NOT_SCORED` | 동일 |
| `inherited_score` | `False` | `False` | 동일 |
| successor ligand digest | canonical | canonical | **동일** |
| successor receptor digest | canonical | canonical | **동일** |
| `successor_scope` | `ligand_and_pocket_hydrogens` | `ligand_and_pocket_hydrogens` | 동일 |
| identity 키 집합 | 9키 | 9키 | 동일 |
| `source_receptor_coordinates_sha256` | canonical(초기 수용체) | canonical(초기 수용체) | 동일 |
| `successor_receptor_coordinates_sha256` | canonical(최종) | canonical(최종) | 동일 |
| `successor_ligand_coordinates_sha256` | canonical(최종) | canonical(최종) | 동일 |
| `stage_receipt_sha256` | 동일 입력이면 동일 | 동일 입력이면 동일 | **동일**(동일 stage receipt) |
| `selection_sha256` | selector digest 기록 | `None` (stage 내부 선택) | 의도적 차이 |
| `source_pose_score` 원본 digest | canonical | legacy JSON (1.1.0 계약) | 의도적 차이(§3) |

`selection_sha256`과 원본 digest 외에는 불일치가 없습니다. `selection_sha256=None`은 refined 경로가 선택을 상위 selector에서 받지 않기 때문이며, 이 필드가 adapter 경로에서만 채워지는 이유를 주석과 테스트로 고정했습니다.

## 3. digest 인코딩 정책

| 컨텍스트 | 함수 | 입력 형식 |
|---|---|---|
| 신규 adapter·진단·successor | `canonical_coordinate_sha256` | float64, C-contiguous, little-endian `<f8`, row-major (N,3) |
| relaxation receipt 1.0.0/1.1.0 | `legacy_json_coordinate_sha256` | 기존 `json.dumps` float 텍스트 (변경 금지, byte-equal 테스트로 동결) |
| 계약 1.2.0+ | `coordinate_sha256_for_contract` | canonical |
| refined-score 결속 | `result.contract`에 따라 분기 | 1.1.0 → legacy, 1.2.0+ → canonical |

기존 receipt의 SHA 의미는 바뀌지 않았습니다. 1비트(0.001 Å) 변경 시 successor 생성이 `AdapterError`로 거절됨도 확인했습니다.

## 4. 교차 검증 결과

```
tests/unit/test_engine_v2_r6_6_cross_path.py ... 3 passed
  1) 두 진입점 successor 계약 일치 (selection_sha256 제외)
  2) 두 경로의 stage_receipt digest 동일 (같은 입력 → 같은 receipt)
  3) pocket H 좌표가 0.15 Å 달라지면 successor receptor identity도 달라짐
```

회귀: 16개 테스트 파일 합집합 **177 passed** (`r6-evidence/r6-6/regression.log`), packaging guards 3 passed, 변경 파일 ruff clean.

## 5. Manifest

`r6-evidence/r6-6/FILE-SHA.tsv` — 29개 항목: 소스 13 + 테스트 16. 이번 회귀 실행에 포함된 테스트 파일 전부와 해당 소스 모듈을 결속했습니다. `constraint_geometry.py`는 해시만 등록하며, import 정리 1건은 reference 분리 구현 증거로 사용하지 않습니다.

## 6. 게이트 상태 (변경 없음)

| 항목 | 상태 |
|---|---|
| 생산 기본 pipeline 활성화 | 미승인 / HOLD |
| 실제 scoring·도킹·6YQW 재채점 | 미승인 (누적 NativeScorerV1 104) |
| R7 다중 표적 | 미승인 |
| R8 scoring 변경 | 미승인 |
| 커밋·병합·푸시 | 미승인 |

## 7. R6-6 심의 시 확인할 것

1. 생산 `pipeline.py` 호출 지점을 어떻게 개방할지 — 현재 adapter는 독립 함수이며, 검색 파이프라인은 여전히 `joint_hydrogen_policy=disabled`와 동일한 경로를 실행합니다
2. successor를 실제 scorer 입력으로 전달하는 계약 — 이번 범위는 `NOT_SCORED` 표식까지이며, scoring 진입점 연결은 미승인 상태
3. `selection_sha256=None`을 소비자가 어떻게 해석해야 하는지 (refined 경로)
4. R7 표적 선정과 NativeScorerV1 예산 재설정
