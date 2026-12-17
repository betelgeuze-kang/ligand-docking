# SF-1A → SF-1B 준비 산출물 필드 커버리지 감사 (MAIN, Wave 9)

## 목적

SF-1A preparation runner가 저장하는 `result.json`, `receptor_reference.json`,
`candidate_arrays/*.json` 만으로 SF-1B prepared-context builder가 요구하는
`PreparedLigandRecord`, `ReceptorRecord`, `ReferenceLigandRecord`를 재구성할 수
있는지 정적으로 확인한다. 실제 CASF 입력 로드·분자 준비·채점은 수행하지 않는다.

도구: `tools/r7/audit_sf1a_sf1b_field_coverage.py` (read-only JSON 감사, RDKit import 없음).
테스트: `tests/unit/test_r7_sf1a_sf1b_field_audit.py` (6 passed).

## 감사 결과 (현재 SF-1A artifact 스키마 기준)

전체 판정: **`sf1b_consumable_without_casf = false`** — 필드 누락이 있으며, 이는
Wave 9 실제 실행 전에 해소되어야 한다. 승인서 초안에는 이 누락을 메우기 위한
필드 추가가 포함되지 않는다(별도 승인 범위).

### 후보 `candidate_arrays/<id>.json`

| 항목 | 현재 상태 |
|---|---|
| `prepared_record` | `PreparedLigandRecord.to_dict()`와 동일(44필드 중 `molecule` 제외 전부 존재) |
| `prepared_record` 내 `molecule` | 없음 (의도적으로 제외) |
| molecule/topology 직렬화 (mol block, bond graph 등) | **없음** |
| 재구성 가능성 | **불가** — SF-1B `prepared_ligand_to_all_atom_system()`이 RDKit Mol 객체의 bond/charge를 필요로 함 |

### `receptor_reference.json`

누락 필드 (`ReceptorRecord` 기준):

- `molecule` 및 직렬화 가능 topology (`receptor_topology_sha256` 포함)
- `receptor_topology_sha256`
- `receptor_heavy_atom_count`
- `receptor_element_counts`
- `pocket_atom_count`
- `pocket_universe`
- `sanitization_policy`
- `target_id`
- `contract`는 `r7-1gpk-preparation-runner/...` 값이며 `PREPARATION_CONTRACT`와 다름

`receptor_reference.json`에는 좌표·원자 순서·pocket index·system hash·reference
좌표/mapping digest는 있으나, 위 필드는 **없음**.

### reference ligand record

`ReferenceLigandRecord` 필드 전부 누락:
`target_id`, `ligand_key`, `mapping_sha256`, `atom_count`, `coordinate_frame`,
`frame_complex_sha256`, `frame_freeze_sha256`, `frame_evidence_contract`.
(reference 좌표·atom order·mapping digest는 `receptor_reference.json`에 존재하나
`ReferenceLigandRecord` 자체는 없음.)

### 파생 가능(누락 아님)

`CandidateBinding` / `CommonTargetRecord` / `BoundPreparationSet`의
`candidate_set_sha256`, `selection_sha256`, `target_contract_sha256`,
`rev7_proposal_sha256`, `rev7_mapping_sha256`, `casf_file_sha256` 등은
승인 artifact + SF-1A result.json에서 파생 가능하나, `molecule` 없는 후보/수용체
레코드는 SF-1B builder 입력으로 `BoundPreparationSet`을 만들 수 없다.

## 결론 및 요구사항

SF-1B prepared-context builder는 현재 SF-1A 산출물만으로는 실행할 수 없다.
다음 중 하나가 별도 승인·보정이 필요하다.

1. SF-1A `candidate_arrays/*.json`에 후보 RDKit molecule 직렬화
   (예: `molecule_mol_block` + canonicalization marker)를 추가하고,
   `receptor_reference.json`에 `ReceptorRecord` 전 필드 + receptor molecule
   직렬화를 추가한다.
2. 또는 SF-1B builder가 SF-1A 산출물을 받지 않고 원본 CASF/동결 complex에서
   직접 레코드를 재구성하도록 계약을 변경한다(단, SF-1A와 동일한 격리 검증·
   runtime identity 조건이 필요).

본 감사는 현 상태를 기록하며, 실행 승인서 초안에 이 누락을 숨기지 않는다.

## Wave 10 해소 기록 (MAIN)

위 결론의 1번(산출물에 직렬화 추가) 방향을 채택해 구현했다. SF-1A는 이제
`r7-sf1a-molecule-artifact/1.0.0` 직렬화(`topology.json`/`coordinates.npy`/`record.json`)와
완전한 `source_record`를 `sf1a-run/`에 저장하고, `r7_sf1a_artifact_store.load_sf1a_run()`이
원본 CASF 없이 `PreparedLigandRecord`/`ReceptorRecord`/`ReferenceLigandRecord`와
`molecule` 객체를 재구성한다. SF-1B 재진입 CLI(`tools/r7/run_sf1b_prepared_reentry.py`)는
이 산출물만으로 common context·proposal identity·worker dry-run을 만든다.
partial/incomplete manifest는 `ARTIFACT_MANIFEST_INCOMPLETE`로 거절된다.
따라서 SF-1B는 원본 재로드 없이 실행 가능하다(원본 재로드 방식은 채택하지 않음).
