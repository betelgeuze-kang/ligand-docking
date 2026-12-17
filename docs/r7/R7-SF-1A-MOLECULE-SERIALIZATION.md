# R7-SF-1A 분자 artifact 직렬화 계약 (Agent A, Wave 10)

계약 구현: `betelgeuze_engine_v2/docking/r7_sf1a_molecule_artifact.py`
테스트: `tests/unit/test_r7_sf1a_molecule_artifact.py` (synthetic only)

SF-1A 준비 산출물만으로 SF-1B가 실행될 수 있도록 ligand와 receptor 분자를
파일 기반 artifact로 직렬화·역직렬화한다. **실제 CASF 분자 파일 로드, native scorer
호출, docking/minimization, production activation은 이 모듈 범위가 아니다.**
evaluator 호출 0회(누적 호출 없음).

## 1. 계약 상수

| 상수 | 값 | 의미 |
|---|---|---|
| `MOLECULE_ARTIFACT_CONTRACT` | `r7-sf1a-molecule-artifact/1.0.0` | 분자 artifact 계약 |
| `LIGAND_KIND` / `RECEPTOR_KIND` | `ligand` / `receptor` | `molecule_kind` 값 |
| `ARTIFACT_FILES` | `topology.json`, `coordinates.npy`, `record.json` | 한 분자 디렉터리의 파일 |

오류는 모두 `MoleculeArtifactError` (`ValueError` 하위)로 fail-closed이며
`code`/`message`를 가진다. 코드: `ARTIFACT_FILE_MISSING`,
`ARTIFACT_FILE_MALFORMED`, `ARTIFACT_DIRECTORY_INVALID`, `ARTIFACT_RECORD_INVALID`,
`ARTIFACT_TOPOLOGY_INVALID`, `ARTIFACT_COORDINATES_INVALID`,
`ARTIFACT_CONTRACT_MISMATCH`, `ARTIFACT_KIND_MISMATCH`, `ARTIFACT_ID_MISMATCH`,
`ARTIFACT_DIGEST_MISMATCH`, `ARTIFACT_EXPECTED_DIGEST_MISMATCH`,
`ARTIFACT_H_PARENT_INVALID`, `ARTIFACT_NONFINITE_COORDINATE`,
`ARTIFACT_INVALID_MOLECULE`, `ARTIFACT_UNSUPPORTED_VALUE`,
`ARTIFACT_SOURCE_RECORD_INVALID`.

## 2. 공개 API

```python
write_ligand_artifact(directory, molecule, *, candidate_id, source_record=None) -> dict
write_receptor_artifact(directory, molecule, *, target_id, source_record=None) -> dict
read_ligand_artifact(directory, *, candidate_id) -> tuple[rdkit_mol, dict]
read_receptor_artifact(directory, *, target_id) -> tuple[rdkit_mol, dict]
verify_ligand_artifact(directory, *, candidate_id,
                       expected_topology_sha256=None,
                       expected_coordinates_sha256=None,
                       expected_charge_sha256=None) -> dict
verify_receptor_artifact(directory, *, target_id, ...동일...) -> dict
artifact_digest_from_molecule(molecule, *, molecule_kind, molecule_id) -> dict
```

쓰기는 디렉터리를 만들고 세 파일을 원자적으로(temp 파일 후 `os.replace`) 기록한 뒤
자체 검증(`verify_*_artifact`)을 통과한 mapping을 반환한다. 읽기/검증은 모든 파일과
내용을 확인한 다음 재구성한 RDKit Mol과 mapping을 반환한다. 반환 mapping의 키는
정확히 다음과 같다.

`contract`, `topology_sha256`, `coordinates_sha256`, `charge_sha256`,
`identity_sha256`, `atom_count`, `bond_count`, `heavy_atom_count`,
`explicit_hydrogen_count`, `residue_identity_sha256`,
`file_sha256` = `{"topology.json", "coordinates.npy", "record.json"}` 각각의 현재
파일 바이트 sha256.

`source_record`는 선택 사항이며 mapping/identity digest에는 포함되지 않는다.
`record.json`에 canonical JSON으로 저장되고 `source_record_sha256`가 함께 기록되며,
읽기 시 canonical JSON 재직렬화가 일치하지 않으면 거절한다.

## 3. 파일 레이아웃과 스키마

한 분자 디렉터리:

- `topology.json`: canonical JSON(`sort_keys`, `separators=(",",":")`, `ensure_ascii=False`,
  `allow_nan=False`). 키: `contract`, `molecule_kind`, `atom_count`, `bond_count`,
  `atoms`, `bonds`.
  - atom: `index`(0..n-1, 순서 = RDKit atom index), `atomic_number`(>=1),
    `formal_charge`, `aromatic`, `hybridization`(`str(atom.GetHybridization())`,
    예: `SP2`), `chiral_tag`(예: `CHI_TETRAHEDRAL_CW`), `isotope`,
    `no_implicit`, `num_explicit_hs`, `radical_electrons`,
    `hydrogen_parent_index` (H이면 무거운 원자 index, 무거운 원자이면 null),
    `residue_identity` (ligand 전부 null; receptor는 아래 5키).
  - receptor `residue_identity`: `residue_name`, `chain_id`, `residue_number`,
    `insertion_code`, `atom_name` (RDKit `PDBResidueInfo` 유래, 값 그대로 보존;
    빈 insertion code는 RDKit처럼 `" "`가 될 수 있음). 하나라도 없으면 쓰기 거절.
  - bond: `begin`, `end`, `order`(`str(bond.GetBondType())`, 예: `SINGLE`,
    `DOUBLE`, `TRIPLE`, `AROMATIC`), `aromatic`, `stereo`
    (`str(bond.GetStereo())`), `stereo_atoms`(길이 0 또는 2),
    `(begin, end)` 오름차순 정렬 및 begin < end.
- `coordinates.npy`: float64, C-order, shape `(n,3)`, 단위 Å, atom 순서와 1:1,
  원자 좌표 그대로(재정렬·이동·스케일 없음). `np.load(..., allow_pickle=False)`로만
  읽으며 pickle 없음.
- `record.json`: canonical JSON. 필수 키 `contract`, `molecule_kind`,
  `id`(ligand는 `candidate_id`, receptor는 `target_id`), `atom_count`, `bond_count`,
  `heavy_atom_count`, `explicit_hydrogen_count`, `digests`(5개 sha256),
  `units` = `{"length":"angstrom","coordinates_dtype":"float64",
  "coordinates_order":"C","coordinates_shape":[n,3]}`. 미래 확장용 추가 top-level
  키는 허용되지만 필수 키·digest·파일 sha256은 재계산 대조한다. `file_sha256`은
  `record.json`에 넣지 않는다(자기 참조 방지).

## 4. Digest 정의 (all lowercase hex sha256, canonical sorted JSON)

- `topology_sha256`: `topology.json`의 canonical JSON payload 전체(payload
  그대로 sort/separators). writer가 canonical JSON으로 쓰므로 통상 파일 바이트
  sha256과 같다.
- `coordinates_sha256`: `coordinates.npy`의 ndarray 데이터가 아니라 위치 행렬의
  float64 little-endian C-order raw bytes sha256. 즉 파일 헤더/헤더 메타데이터와
  무관하게 좌표 값에 결속된다. (numpy `np.ascontiguousarray(...).astype("<f8")`.)
- `charge_sha256`: `{"contract": ..., "formal_charges": [atom 순서 int...],
  "total_formal_charge": sum}` canonical sha256.
- `residue_identity_sha256`: `{"contract": ..., "molecule_kind": kind,
  "atoms": [{"index": i, residue_identity 5키} ...]}` canonical sha256.
  ligand는 `atoms: []`인 canonical payload의 digest
  `0eb817d38365594bf71621dd6b1b2114e01780cfec90b7ac913b3b28fc1e4e0f`로 비-null이며,
  receptor는 모든 원자의 residue identity가 포함된다.
- `identity_sha256`: 위 4개 digest + `contract`, `molecule_kind`, `id`,
  `atom_count`, `bond_count`, `heavy_atom_count`, `explicit_hydrogen_count`의
  canonical sha256. `file_sha256`과 `source_record`는 제외된다(파일 재작성·메타
  첨부가 분자 identity를 바꾸지 않도록).
- `file_sha256`: 각 파일 현재 바이트 sha256. `record.json`은 `digests`의
  `identity_sha256`, `topology_sha256`, `coordinates_sha256`, `charge_sha256`,
  `residue_identity_sha256`를 담는다.

## 5. 왕복 및 거절 정책

- 왕복 보존: atom 순서/개수, 원소·formal charge·aromatic·hybridization·
  chiral tag·isotope·`no_implicit`·explicit H 수·radical electrons, bond
  graph/endpoints/order/aromaticity/stereo, explicit H의 parent mapping,
  좌표의 bitwise float64 값, receptor PDB residue identity. 재구성 Mol에 대해
  `artifact_digest_from_molecule` 및 SF-1A 준비 helper(`_topology_sha256`,
  `_charge_sha256`, `_atom_typing_sha256`, `_hydrogen_parent_map_sha256`,
  `_coordinates_digest`, receptor의 `receptor_topology_sha256`/
  `receptor_coordinates_sha256`)가 원본과 일치함을 테스트로 확인한다.
- 재구성은 atom/bond property와 conformer를 설정하고
  `UpdatePropertyCache(strict=False)`로 RDKit valence 캐시만 채운다.
  **`Chem.SanitizeMol` 등 화학을 바꿀 수 있는 sanitization은 수행하지 않는다**
  (쓰기·읽기 모두 원본 Mol을 복제/수정하지 않으며, 읽은 Mol은 저장된 속성을 그대로
  사용). explicit H count/order를 보존하기 위해 암묵 H를 추가하지 않는다.
- atom 순서 변경(DDL 없이 index/좌표/참조 위치 재배열)은 topology payload와
  digest가 달라져 `ARTIFACT_DIGEST_MISMATCH` 또는 구조 검증 오류로 거절된다.
- 1-bit 좌표 변조: `record.json` digest와 `coordinates_sha256`이 대조되므로
  재계산 전까지 탐지되며, 파일 sha와 함께 변조 시 `ARTIFACT_DIGEST_MISMATCH`.
  non-finite(NaN/Inf) 좌표는 쓰기·읽기 모두 `ARTIFACT_NONFINITE_COORDINATE`.
- bond order 변조: `topology_sha256`/`record.json` 대조 실패.
  formal charge 변조: `charge_sha256` 대조 실패(오류 메시지에 "formal charge").
  H-parent 변조: H의 `hydrogen_parent_index`와 incident bond 불일치,
  parent가 무거운 원자인지, H가 정확히 1개 무거운 parent를 갖는지 검증해
  `ARTIFACT_H_PARENT_INVALID`.
- 그 외 거절: 누락 파일, malformed JSON·중복 키·비허용 NaN/Infinity JSON 상수,
  잘못된 contract/kind/id, counts·dtype·shape·C-order 불일치, 알 수 없는 원소/값,
  receptor residue identity 누락, topology atom index 불연속, bond 순서/endpoint
  오류, stereo atom index 오류.
- `verify_*_artifact`의 `expected_*_sha256`를 주면 각각 대조 실패 시
  `ARTIFACT_EXPECTED_DIGEST_MISMATCH`로 거절한다. SF-1B/MAIN에서 준비 record의
  digest와 교차 검증하는 용도다.

## 6. 이 단계에서 하지 않는 것

- 실제 CASF 분자 파일(1gpk 등) 로드/사용, production activation 없음.
- native scorer 호출 0회, docking search/minimization 없음, evaluator 호출 0회.
- commit/merge/push 없음. 기존 테스트·evidence 수정/약화 없음.
- 실제 좌표/화학 검증(과학적 유효성)은 SF-1B 이후 범위다.

## 7. 테스트와 evidence

- `tests/unit/test_r7_sf1a_molecule_artifact.py`: synthetic RDKit 분자만 사용.
  37-atom ligand(18 heavy, 19 explicit H, C15H19N2O+, 1gpk 후보 조성 근사)와
  다중 residue/chain receptor peptide(`GAG`, GLY/ALA/GLY, chain A/B)로 왕복,
  digest, atom-order permutation, 1-bit 좌표 변조, bond order/formal charge/H-parent
  변조, 파일·dtype·shape·contract·id·residue identity 거절, source_record 처리 검증.
- Evidence bundle: `r7-evidence/r7-1gpk-molecule-serialization-w10/`
  (검증 스크립트, json, pytest/ruff 로그, `FILE-SHA.tsv`).
  `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/r7-1gpk-molecule-serialization-w10/FILE-SHA.tsv`
  로 manifest 검증.
