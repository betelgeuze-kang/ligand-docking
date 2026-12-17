# R7-SF-1A 산출물 저장소·완전 재구성 계약 (Wave 10)

- 상태: **합성 QA 전용 / HOLD** — 실제 CASF/1gpk 파일 로드, 분자 준비, 최소화, 도킹,
  채점, production 활성화는 하지 않는다. Evaluator 호출 증가는 **0회**(누적 104회 유지).
- 모듈:
  - `betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py` (신규 저장소/로더)
  - `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py` (저장소 통합)
  - `betelgeuze_engine_v2/docking/r7_sf1a_molecule_artifact.py` (Agent A 공유 직렬화기,
    이 문서 작성자는 해당 파일을 수정하지 않는다)
- 테스트: `tests/unit/test_r7_sf1a_artifact_store.py`
- 증거: `r7-evidence/r7-1gpk-artifact-store-w10/`

SF-1B가 원본 CASF 파일을 다시 읽지 않고 SF-1A 준비 결과를 완전 재구성할 수 있도록
receptor, pinned reference ligand, 후보별 prepared ligand의 전체 레코드와 molecule을
실행 디렉터리에 저장한다. `artifact_manifest.json`은 모든 파일과 molecule digest를
결속하며, 부분/실패 후보가 있는 실행은 `complete=false`로 기록되어 SF-1B 로더가
거부한다.

## 1. 계약 버전

| 항목 | 값 |
|---|---|
| 저장소 계약 | `r7-sf1a-artifact-store/1.0.0` |
| manifest 계약 | `r7-sf1a-artifact-manifest/1.0.0` |
| reference source record 계약 | `r7-sf1a-reference-record/1.0.0` |
| molecule artifact 계약 (Agent A) | `r7-sf1a-molecule-artifact/1.0.0` |
| runner 계약 (변경 없음) | `r7-sf1a-preparation-runner/1.0.0` |

## 2. 실행/출력 디렉터리 레이아웃

```text
sf1a-run/
  approval.json
  claim_receipt.json
  result.json
  failure_ledger.json
  artifact_manifest.json
  receptor/
    topology.json
    coordinates.npy
    record.json
  reference/
    topology.json
    coordinates.npy
    record.json
  ligands/<candidate_id>/
    topology.json
    coordinates.npy
    record.json
```

- 기존 runner 산출물(`candidate_arrays/`, `receptor_reference.json`, `progress.json`,
  `supervisor_failure.json`)은 그대로 유지된다.
- `approval.json`은 러너가 preflight/claim 이후 실행 시작 시 canonical JSON으로 원자
  기록하고 재로딩 비교한다. 기존 승인/claim/result/failure ledger 의미는 바뀌지 않는다.
- `artifact_manifest.json`은 모든 산출물과 root 문서가 기록된 뒤 가장 마지막에
  기록된다. 기존 manifest가 있으면 `ARTIFACT_STORE_FAILED`로 덮어쓰기를 거부한다.
- 생성 후 self-verification이 실패하면 manifest를 제거하고 실패를 전파한다(fail-closed).

## 3. Molecule artifact와 JSON record

각 molecule artifact는 Agent A 직렬화기가 세 파일을 원자적으로 기록한다.

- `topology.json`: 원자/결합 그래프, formal charge, hybridization, explicit H,
  H-parent map, receptor 원자별 residue identity 포함. canonical JSON.
- `coordinates.npy`: float64, C-order, Angstrom, shape `(atom_count, 3)`.
- `record.json`: Agent A 핵심 스키마(`contract`, `molecule_kind`, `id`, `atom_count`,
  `bond_count`, `heavy_atom_count`, `explicit_hydrogen_count`, `digests`, `units`)에
  저장소가 넘긴 `source_record`(canonical JSON-able dataclass 전체 필드)와
  `source_record_sha256`을 추가한다. 핵심 키는 덮어쓰지 않는다.
- pickle은 사용하지 않는다.

### 3.1 dataclass 전체 필드 보존

- **PreparedLigandRecord**: `write_ligand_artifact_with_record(directory, record)`가
  `prep.verify_prepared_ligand(record)`로 검증한 뒤 `record.to_dict()` 전체를
  `source_record`로 저장한다. topology, formal charges, atom order, explicit H,
  H-parent map, protonation/preparation policy, digests, candidate/ligand 식별자 등
  모든 필드가 보존된다. 로더는 `read_prepared_ligand_record(directory,
  candidate_id=...)`로 `(PreparedLigandRecord, mapping)`을 재구성한다.
- **ReceptorRecord**: `write_receptor_artifact_with_record(directory, record)`가
  `prep.verify_receptor_record(record)`로 검증한 뒤 `record.to_dict()` 전체를
  `source_record`로 저장한다. topology/coordinates, residue identities, pocket 정의,
  target/policy, sanitization, protonation 필드가 모두 포함된다. 로더는
  `read_receptor_record(directory, target_id=...)`로 `(ReceptorRecord, mapping)`을
  재구성한다.
  - 합성 QA receptor처럼 PDB residue 정보가 없는 원자는 원본 molecule을 수정하지 않고
    복사본에 결정적 `UNK/A/1` residue identity를 채워 serializer 계약을 만족시킨다.
    레코드 필드 자체는 원본 그대로 보존된다.
- **ReferenceLigandRecord**: `write_reference_artifact(directory, molecule, record)`가
  heavyweight-only pinned reference를 `source_record` envelope
  (`contract="r7-sf1a-reference-record/1.0.0"`, `record`, reference coordinate SHA,
  atom count, atom order)와 함께 저장한다. 로더는 `read_reference_record(directory)`로
  `(ReferenceLigandRecord, molecule, mapping)`을 재구성한다.

### 3.2 artifact mapping 공통 키

Agent A writer/reader/verify가 반환하는 11개 키:
`contract`, `topology_sha256`, `coordinates_sha256`, `charge_sha256`,
`identity_sha256`, `atom_count`, `bond_count`, `heavy_atom_count`,
`explicit_hydrogen_count`, `residue_identity_sha256`,
`file_sha256{"topology.json", "coordinates.npy", "record.json"}`.

저장소는 mapping 키 집합, 64-hex digest, 정수 count, 세 파일 SHA를 엄격히 검증한다.
model topology/charge/H-parent/residue identity는 재구성 후 `prep` 검증 함수와 digest로
재확인한다.

## 4. `artifact_manifest.json`

canonical JSON(bytes + trailing newline)으로 결정적으로 기록하며, 같은 입력은 같은
바이트를 만든다. 주요 필드:

- `contract`, `store_contract`
- `run_identity`: `approval_id`, `approval_sha256`, `approval_nonce`, `target_id`,
  `preparation_policy`, `candidate_ids`, `claim_sha256`
- `status`, `complete`, `required_candidate_ids`
- `candidates`: 후보별 `candidate_id`, `status`, `failure`,
  `failure_recorded_in_failure_ledger`, `artifact_directory`, `artifact`
- `candidate_statuses`
- `receptor`: `target_id`, `artifact_directory`, `artifact`
- `reference`: `ligand_key`, `artifact_directory`, `artifact`, `record`
- `molecule_digests`: receptor/reference/candidate별 artifact mapping
- `approval_file_sha256`, `claim_receipt_file_sha256`, `result_file_sha256`,
  `failure_ledger_file_sha256`, `result_sha256`, `failure_ledger_digest_sha256`
- `file_digests`: manifest 자신을 제외한 모든 실행 파일의 `{sha256, size}`
- `artifact_files`: 정렬된 `{path, sha256, size}` 목록
- `counts`: `required_candidates`, `completed_candidates`, `failed_candidates`,
  `not_run_candidates`, `artifact_files`

`complete=true`는 다음을 모두 만족할 때만 참이다: `status=="COMPLETED"`, 모든 필수
후보가 `COMPLETED`이고 artifact mapping 존재, receptor/reference artifact와 reference
record 존재·검증 통과, failure ledger와 결과 row/failure가 일치, 선언된 파일 digest
전부 일치. 그 밖의 경우 manifest는 감사 가능하도록 기록되지만 `complete=false`이며
`load_sf1a_run`은 `ARTIFACT_MANIFEST_INCOMPLETE`로 거부한다.

## 5. 실패 회계와 fail-closed

- 후보 수준 ligand/coordinate evidence 저장 실패는 해당 후보를 `FAILED`로 기록하고
  `failure_ledger.json`에 실패(`CANDIDATE_ARTIFACT_PERSISTENCE_FAILED`)를 남긴 뒤 다음
  후보를 계속한다. 이때 manifest는 `complete=false`, 로더는 실행을 거부한다.
  부분 artifact 파일이 디스크에 남아도 manifest가 완료로 인정하지 않는다.
- 승인/claim/result/failure ledger 영속화·reload 검증 실패, receptor/reference artifact
  저장 실패처럼 실행 전체의 무결성을 깨는 실패는 기존 stop 정책대로 즉시 중단한다.
- 누락/변조된 파일, 잘못된 manifest, 불완전 manifest는 각각
  `ARTIFACT_MANIFEST_MISSING`, `ARTIFACT_MANIFEST_INVALID`,
  `ARTIFACT_MANIFEST_INCOMPLETE`로 닫힌다. 파일 재해시와 molecule artifact 재검증이
  모두 수행된다.

## 6. `result.json` 확장

기존 wrapper 필드(`contract`, `kind`, `result`, `scorer_status`,
`preparation_binding_sha256`, `result_sha256`)와 기존 `result` 스키마는 유지하고,
opt-in `artifacts` 블록을 추가한다. 이 블록은 manifest 파일명/계약, 완료 여부,
후보 status, count, molecule digest, receptor target id, reference ligand key를 담아
SF-1B가 manifest로 바로 이어진다. 기존 `result_sha256`은 `result` payload digest로
유지된다.

## 7. 공개 API

- 쓰기:
  - `write_ligand_artifact_with_record(directory, record) -> mapping`
  - `write_receptor_artifact_with_record(directory, record) -> mapping`
  - `write_reference_artifact(directory, molecule, record) -> mapping`
  - `build_result_artifact_reference(...) -> dict`
  - `assess_run_completeness(...) -> dict`
  - `write_artifact_manifest(run_dir, ...) -> dict`
- 읽기/검증:
  - `read_prepared_ligand_record(directory, *, candidate_id)` (별칭
    `read_requested_ligand_record`)
  - `read_receptor_record(directory, *, target_id=...)`
  - `read_reference_record(directory)`
  - `verify_artifact_manifest(run_dir) -> dict`
  - `load_sf1a_run(run_dir) -> LoadedSF1ARun`
- `LoadedSF1ARun`은 manifest/verification, approval, claim receipt, result,
  failure ledger, `ReceptorRecord`, `ReferenceLigandRecord`와 reference molecule,
  후보별 `PreparedLigandRecord`와 molecule, candidate set/common target/bound set,
  `complete`/`status`/`synthetic_qa`/`artifacts`를 제공한다.

## 8. 검증과 경계

합성 테스트는 전체 runner 실행, manifest/layout, 모든 dataclass 필드 재구성,
molecule topology/charge/H-parent/좌표 bit-identical 복원, manifest 결정성/덮어쓰기
거부, 변조 파일 거부, 후보 배열/토폴로지 저장 실패 시 failure ledger 기록과 불완전
manifest 거부를 검증한다.

실제 CASF/1gpk 파일 로드, scorer/native extension 호출, 도킹, 최소화, production
활성화는 이 계약 범위 밖이며 수행하지 않는다. Evaluator 호출은 0회 추가된다.
