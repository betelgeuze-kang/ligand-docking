# R6-3 REV3 + R6-4 보고서 — 계약 보정과 opt-in 파이프라인 배선

기준 커밋 `b1ed53c56`, 작업 트리 `.worktrees/r6`. 이 라운드 실행 범위: synthetic 테스트
159→160건, packaging guard, ruff(변경 파일). 실제 표적 실행·scoring·OpenMM·전체 스위트·커밋 없음.

## 1. REV3 — 계약 보정 (m01897 P0/P1)

| 항목 | 이전 | 지금 |
|---|---|---|
| P0-1 분모 | `input < accepted+rejected+failed` | `input == accepted+rejected+failed` **정확 일치** |
| P0-1 중복 | 없음 | 3집합 내부 중복 및 상호 교집합 거절 |
| P0-1 전건 실패 | 일반 예외 | `fail_on_pose_error=False`면 **실패 ID·사유 보존한 receipt** 반환 |
| P1-1 계약 버전 | 전부 1.0.0 | relaxation/stage/search **1.1.0**, legacy 1.0.0 집합 명시 |
| P1-2 SHA | 5파일 | **18파일**(소스 11 + 테스트 7), `FILE-SHA.tsv` |

- 계약 호환 정책: 1.0.0 페이로드에서 제거된 키는 없으므로 legacy는 읽기 가능. 새 키·새 config
  값이 추가될 수 있어 1.1.0으로 올렸다. `LEGACY_*`·`SUPPORTED_*` 집합과 `is_supported_contract()`로
  판정을 코드화했다(relaxation·stage).
- stage 전건 실패 시 `successor_scope == "none"` — 아무것도 완화하지 않았는데 scope를 주장하지 않는다.
- `h_h_contact_kj_mol_angstrom2 = 0.0`은 **대조군**으로 허용(음수는 거절). 접촉 항 on/off가
  실제로 결과를 바꾸는지를 테스트가 고정한다.

### P0-2 대조군 (`test_engine_v2_rev3_contrast_contracts.py`, 7건)

| 대조 | 실측 |
|---|---|
| L — receptor 고정 | ligand H (1.400→1.017, −0.399), receptor 이동 0 |
| R — 동일 시작, 양쪽 이동 | ligand H (1.086, −0.114), receptor H 이동 **0.49995 Å**(상한 0.5) |
| Contact off | receptor H 이동 **0.0**, ligand endpoint도 R과 0.02 Å 이상 다름 |
| Non-mobile | 명시 안 된 두 번째 receptor H 불변 |
| Rollback | REV2 테스트에서 양쪽 원복(유지) |

핵심 assertion: **같은 시작 좌표에서 receptor H가 mobile인지만 달라도 ligand H endpoint가
0.005 Å 이상 달라진다** — 공동 접촉 항이 최적화 결과에 실제로 참여한다는 증거다.

## 2. R6-4 — 파이프라인 opt-in adapter

새 모듈 `betelgeuze_engine_v2/docking/pipeline_joint_hydrogen.py`
(계약 `pipeline-joint-hydrogen-adapter/1.0.0`).

```
policy = disabled (기본)  →  unchanged=True, receipt/successor 없음, 좌표 무접촉
policy = joint_hydrogen   →  PocketHydrogenSelector → JointRelaxationStage
                          →  geometry guard → SuccessorPoseScoringInput(score_status=NOT_SCORED)
```

| 구성 | 계약 |
|---|---|
| `PocketHydrogenSelectionSettings` | `ligand_contact_cutoff`(기본 4.0 Å) 또는 `explicit_context_indices`; H는 **heavy parent 정확히 1개**여야 선택 가능; 그 외는 `excluded_hydrogen_count`로 집계 |
| `PocketHydrogenSelection` | context/system index 분리(`receptor_system_indices`), parent index, 정렬 고정, `selection_sha256`, 빈 선택 정책(`skip`/`error`) |
| `SuccessorPoseScoringInput` | `score_status="NOT_SCORED"` 강제, `inherited_score=True` 생성 자체가 예외, 원점수는 참조용으로만 보존, successor/receptor sha와 receptor identity 결속 |
| `JointHydrogenAdapterOutcome` | `unchanged`, `successor_pose_ids`, `adapter_rejected_pose_ids`, `accounting`, `rejection_reasons` |

### D. 방어 조건 구현

`validate_successor_geometry()` — relaxation 에너지와 **독립적으로** 기하를 검사한다.

1. mobile receptor H 이동 상한(기본 0.5 Å)
2. 고정 receptor heavy 원자 변위(>1e-9 Å면 거절)
3. receptor 내부 신규 H–H 단거리(<1.6 Å이면서 악화)
4. mobile H ↔ ligand heavy 신규 단거리(<1.9 Å이면서 악화)
5. 비유한 좌표/에너지
6. ligand 원자 이동 상한

위반 시 successor를 만들지 않고 `rejection_reasons`에 남긴다(원본 보존). adapter 회계:

```
input_pose_count == successor_count + adapter_rejected_count + stage_failed_count
```

### 2.1 실제 검색 결과 객체 연결 (R6-4 후속)

`successors_from_refined_search(outcome, source_scores, ...)` 추가 — synthetic pose 목록이 아니라
`JointHydrogenRefinedSearchOutcome`(stage receipt·joint config·failure rows 포함)을 그대로 받아
`NOT_SCORED` successor를 만든다.

- score record는 **relaxation이 실제로 소비한 좌표 digest**(`result.initial_coordinates_sha256`)와
  일치해야 한다. 다른 시작 포즈의 점수를 붙이는 것을 거절.
- 거절/실패/성공 3계층이 모두 `input_pose_count`와 정확히 일치해야 payload가 만들어지며,
  아니면 `JointHydrogenAdapterError`.
- successor identity에 `stage_receipt_sha256`을 넣어 원본 receipt와 결속.

## 2.2 R6-4 REV2 보정 (P0-1/P0-2/P0-3, P1)

- **좌표 digest 단일화** — `docking/coordinate_digest.py` 신설. canonical은 float64·C-contiguous·
  little-endian·row-major `(N,3)`·원자 순서 보존이며 바이트 단위로 명시했다. 1.0.0/1.1.0 receipt의
  JSON digest는 `legacy_json_coordinate_sha256`으로 보존하고, `coordinate_sha256_for_contract`가
  계약별 인코딩을 선택한다. adapter의 공개 `coordinates_sha256`은 canonical로 통일됐고,
  refined-search 결속은 결과의 `contract`가 1.1.0이면 legacy 인코딩으로 검증한다.
  독립 계산값·1비트(nextafter) 변경 거절 테스트 추가.
- **원자쌍 단위 충돌 검사** — 전체 최솟값 비교 대신 `after < threshold & after < before`로
  receptor H–H와 mobile H↔ligand heavy를 쌍별 비교한다. 기존 1.20 Å 충돌이 그대로 있고
  새 쌍이 2.50→1.30 Å로 악화되는 대조군에서 새 충돌만 검출(전체 최솟값은 불변).
  사유에 원자 인덱스·전후 거리를 기록하고 전체 최솟값은 별도 요약으로 남긴다.
- **successor identity 분리** — `source_receptor_coordinates_sha256`,
  `successor_receptor_coordinates_sha256`, `successor_ligand_coordinates_sha256`,
  `selection_sha256`, `stage_receipt_sha256`, `relaxation_contract`, `successor_scope`를
  별도 키로 분리한다. 두 pose의 최종 receptor digest가 다르면 identity도 달라진다.
- **빈 pocket 선택 계약** — adapter가 `empty_selection`을 존중한다. `skip`은 원본 보존·
  `skip_reason="empty_pocket_selection"`·successor 없음, `error`는 명시적 예외.
- refined-search 경로도 selection digest를 별도 키로 두되, outcome이 선택 설정을 보존하지
  않으므로 `selection_sha256`은 `null`이고 mobile H 인덱스는 receipt에 남는다(한계로 기록).
- `constraint_geometry.py`의 import 정리는 되돌렸다 — reference 분리 증거로 사용하지 않는다.

## 2.3 R6-5 CLI/API (opt-in)

`docking/joint_hydrogen_cli.py` — 기본값 `hydrogen_geometry_policy=legacy`,
`joint_hydrogen_policy=disabled`(production 기본과 동일). 연구용 설정은
`--hydrogen-geometry-policy reject_invalid --policy joint_hydrogen`.

```
python -m betelgeuze_engine_v2.docking.joint_hydrogen_cli \
  --input spec.json --hydrogen-geometry-policy reject_invalid --policy joint_hydrogen
```

결과에는 후보별 original(좌표·점수·ID), relaxed(좌표·최대 이동량), pocket H(선택 수·context/
system index·selection digest), geometry guard(통과·사유), successor(`NOT_SCORED`·상속 금지),
provenance(adapter/stage/source digest, 입력 파일 digest)가 포함된다. `reject_invalid`는
`hydrogen_geometry.preflight_hydrogen_geometry`(H당 heavy 이웃 1개, X–H 기준 길이 ±0.25 Å,
H–H ≥1.30 Å)로 도킹 전 차단하고 exit 2로 사유를 돌려준다. 채점·서치·OpenMM·GPU 호출 없음.

## 3. 검증 결과 (실행 증거)

```
174 passed in 8.51s      # R6 union: 기존 105 + polar 14 + scoring 14 + rev2 9 + rev3 7 + r6-4 12 + rev2 9 + CLI 4
3 passed               # packaging guards (AST: prohibited_dense_operation 포함)
ruff (변경 11 소스)     # All checks passed
```

- **P1-2 합집합 확정**: 105 기존 테스트는 이 union에 그대로 포함되어 전부 통과한다(polar 14·
  scoring 14는 105 구성에 없던 파일로, 이번 union에서 28건 추가 통과). 114·161은 폐기하고
  **174**로 기록한다. 실행 파일 목록은 manifest 15개 테스트 파일 그대로다.
- packaging guard가 `torch.cdist`를 금지해 수동 거리 계산으로 교체했다(AST 가드 통과).
- ruff 잔여 2건은 `trajectory_codec.py`의 기존 오류로 이번 변경 범위 밖이다(git diff 무변경).

## 4. 남은 한계·미승인 사항

- 실제 생산 `pipeline.py` 호출 지점은 **아직 연결하지 않았다**. 이번 산출물은 adapter 계약과
  synthetic 검증이며, production profile 자동 활성화는 없다(승인 범위 D까지).
- 재채점 인터페이스는 "successor + NOT_SCORED" 상태 생성까지다. 실제 scorer 호출은 미승인.
- receptor H의 H–X–H angle·비결합 내부 충돌 항은 여전히 energy 모델에 없다(guard로만 차단).
- 이 결과는 도킹 성능 개선의 증거가 아니다. R7 독립 표적 검증 전까지는 프로토콜 개선이다.
