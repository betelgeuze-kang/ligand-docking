# R7-SF-1A 1gpk 입력 준비 계약 (REV2·명시적 H 보존)

- 계약 ID: `r7-sf1a-input-preparation/2.0.0`
- 요청 계약 ID: `r7-sf1a-input-preparation-request/2.0.0`
- 준비 모듈: `betelgeuze_engine_v2/docking/r7_1gpk_preparation.py`
- 실행 러너 모듈: `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py`
- 테스트: `tests/unit/test_r7_1gpk_preparation.py`, `tests/unit/test_r7_1gpk_preparation_runner.py`
- 현재 상태: **PENDING_APPROVAL / HOLD** — 실제 1gpk 파일 로드, 실제 분자 준비, 최소화, 도킹, scorer 호출은 별도 명시적 승인 대상이다.
- Evaluator: 이 계약에서 허용된 호출 **0**, 작성 시점 전역 누적 **104**, 계약 후에도 **104** 유지. NativeScorerV1/native extension은 import/호출하지 않는다.

## 1. 범위와 불변식

실제 R7-1A-2 동결 입력의 1gpk 후보(`1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`)와 reference ligand(`1gpk_ligand`)는 모두 명시적 H를 포함한다. 각 입력은 **총 37 원자 = 18 heavy + 19 H, 원소 조성 C15H19N2O, net formal charge +1**이다. 이 계약은 heavy-only 가정을 제거하고 두 준비 정책을 정의한다.

### 1.1 준비 정책

| 정책 | 상수 | 적용 | 동작 |
| --- | --- | --- | --- |
| `PRESERVE_EXPLICIT_H` | `r7-sf1a-preserve-explicit-h/1.0.0` | **SF-1A 기본값** | 입력의 37 원자 좌표·원자 순서를 그대로 보존. H를 제거/재생성하지 않음. 원자 수(37/18/19), 조성(C15H19N2O), 결합 그래프, formal charge(+1), 전체 좌표·순서 보존, H-heavy parent mapping, 기존 `hydrogen_geometry` 기하 검증을 모두 통과해야 함. |
| `REBUILD_H_FROM_HEAVY` | `r7-sf1a-rebuild-h-from-heavy/1.0.0` | **명시적 opt-in 전용**(별도 비교 실행) | 입력이 명시적 H를 포함해도 H를 strip한 뒤 검증된 `hydrogen_geometry` 경로로 H를 재구성. heavy-only 입력도 허용. 정책값을 명시하지 않으면 사용하지 않음. |

불변식:

1. 정책은 `PRESERVE_EXPLICIT_H` 또는 `REBUILD_H_FROM_HEAVY`만 허용한다. 알 수 없는 정책은 `PREPARATION_POLICY_INVALID`로 거부한다.
2. `PRESERVE_EXPLICIT_H`에서 heavy-only 입력은 `EXPLICIT_HYDROGEN_MISSING`으로 거부한다. 명시적 H 입력의 H를 자동으로 재생성하지 않는다.
3. Sanitization은 필수이며 실패 시 `SANITIZATION_FAILED`로 거부한다.
4. H 추가는 `REBUILD_H_FROM_HEAVY`에서만 RDKit `AddHs(addCoords=True)`로 수행한다. 이미 H가 있는 입력을 strip한 뒤 재구성하며 **이중 H 추가는 금지**한다. 기하/결합 검증 실패 시 자동 재생성·수리 없이 즉시 abort한다.
5. `REBUILD_H_FROM_HEAVY`에서 H 추가 전후 heavy atom 좌표는 bit-identical(허용 오차 정확히 `0.0 Å`)이어야 하고 heavy atom 순서·결합 topology·formal charge가 변하면 거부한다.
6. H 기하는 기존 `docking.hydrogen_geometry.validate_hydrogen_geometry` 게이트(X–H 결합 0.10 Å, H–X–H 각도 12°, 비결합 H···H 최소 1.20 Å)를 재사용한다. Geometry repair는 하지 않는다.
7. 원자 수·조성·결합 그래프·formal charge·원자 순서·좌표 변조는 모두 fail-closed로 거부한다.
8. `source_coordinate_sha256`·`prepared_coordinate_sha256`·`heavy_coordinates_sha256_before/after`·`hydrogen_parent_map_sha256` 등 조정 증거가 기록값과 다르면 거부한다.
9. Protonation/charge는 입력의 explicit formal charge만 사용한다. tautomer/pH 추정, 부분 전하 부여는 하지 않는다. 선언된 net formal charge와 불일치하면 거부한다. Radical은 `RADICAL_UNSUPPORTED`로 거부한다.
10. H-heavy parent mapping은 각 H가 결합한 heavy atom 인덱스를 기록하며, 변조/누락 시 `HYDROGEN_PARENT_MAP_INVALID`로 거부한다.
11. REV7 proposal SHA는 **요구하지 않는다**. 실제 REV7 output TSV에는 `mapping_sha256`, `frame_complex_sha256`, `frame_freeze_sha256` 컬럼만 있고 `rev7_proposal_sha256` 컬럼은 없다. 값을 생성/backfill하지 않으며 `rev7_proposal_sha256=None`이 정상이다. 호출자가 값을 명시한 경우에만 대칭 검증한다.
12. 후보 결속 순서: 동결 CASF 파일 SHA → REV7 candidate ID + mapping SHA → SF-1A 분자 준비 → prepared ligand/receptor SHA → SF-1B 공통 context → `DockingProposal` fingerprint 최초 생성 → SF-1C scoring 승인. Fingerprint는 위 결속이 모두 검증된 뒤에만 생성한다.

## 2. 고정 식별자 (verified pins)

| 필드 | 값 |
| --- | --- |
| target | `1gpk` |
| approved candidate ids (순서 고정) | `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231` |
| candidate_set_sha256 | `948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489` |
| selection_sha256 | `cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd` |
| selection.json file sha256 | `5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996` |
| REV7 population rows sha256 (`r7-evidence/r7-1a3b-rev7/selection/eligibility.rows.tsv`) | `21cde3350d29b6dff4b69cf6a27a2b45fb7fd6560d0d0242dda7e1b5947e9a18` |
| REV7 results TSV sha256 (`r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv`) | `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a` |
| 후보별 heavy atom count | `18` |
| 후보별 expected H count | `19` |
| 후보별 expected total atom count | `37` |
| 후보별 elemental composition | `C15H19N2O` (`C` 15, `H` 19, `N` 2, `O` 1) |
| 후보별 expected net formal charge | `+1` |
| reference ligand key | `HUP:A:1540 ` (trailing space 포함) |
| reference mapping_sha256 (REV7 atom-correspondence result digest) | `5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645` |
| reference-mapping artifact byte SHA (`REFERENCE_MAPPING_ARTIFACT_SHA256`, `r7-sf1a-reference-mapping-artifact.json`) | `e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e` |
| reference coordinates SHA (`reference_coordinates_sha256`) | `null` / `PENDING_COORDINATE_BINDING` (승인 준비 단계에서 결속; 현재 미생성) |
| reference artifact contract | `r7-sf1a-reference-mapping-artifact/1.0.0` |
| reference atom count | `18` (heavy-only reference identity; 실제 CASF `1gpk_ligand` 입력은 37 원자 explicit-H) |
| frame complex sha256 | `e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08` |
| frame freeze sha256 | `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30` |
| reference frame contract | `r7-1b6-frame-evidence/1.0.0` (`CARTESIAN_FROZEN_COMPLEX`) |

후보별 동결 CASF 파일 이름·SHA와 REV7 mapping SHA:

| candidate_id | frozen filename (`file`, 확장자 없음) | CASF file sha256 | REV7 mapping sha256 |
| --- | --- | --- | --- |
| `1gpk_159` | `1gpk_159` | `4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad` | `2f009ea8af34219c9432a2ee965617600e84b811f276c7b6b1ff93d2570dd0b4` |
| `1gpk_182` | `1gpk_182` | `c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038` | `82edaf39883b51890b53bbd56277a23d1dc50b5b8309e72130ce2663bde0424f` |
| `1gpk_194` | `1gpk_194` | `7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72` | `3163bc79687c292fbe78c81b216a458c9b220fe51b77131d827f6ba8c72a4967` |
| `1gpk_231` | `1gpk_231` | `747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe` | `e626e7a6dd364b67f36471b072cf16600658fd3f074e2f1d86a275bf4edb402e` |

Frozen filenames have **no** `.pickle` extension. `FROZEN_CASF_CANDIDATE_FILENAMES`,
`FROZEN_CASF_FILE_SHA256`, `FROZEN_CASF_CANDIDATE_BINDINGS`, and
`frozen_casf_candidate_bindings()` export the candidate_id + filename + SHA map;
`prevalidate_frozen_casf_candidate_binding(candidate_id, filename=..., sha256=...)`
rejects unknown ids (`CANDIDATE_NOT_APPROVED`), any non-frozen filename
(including `1gpk_159.pickle`; `INVALID_FIELD`), malformed SHA (`INVALID_SHA256`),
and SHA mismatch (`CASF_FILE_SHA_MISMATCH`).

Reference ligand CASF 파일 SHA: `1gpk_ligand` = `48613c7f493e0a8d575d7545009b7fdae577ee568aece4aee9f1a277b111f72d` (동결 manifest 파일명 `1gpk_ligand`, 확장자 없음).

`verify_frozen_binding_pins(rev7_rows_sha256=..., casf_file_sha256_by_candidate=..., mapping_sha256_by_candidate=...)`는 위 REV7 TSV SHA, 4개 CASF 파일 SHA, 4개 mapping SHA를 모두 요구하며 누락/불일치 시 각각 `REV7_ROWS_SHA_MISMATCH`, `CASF_FILE_SHA_MISMATCH`, `REV7_MAPPING_SHA_MISMATCH`로 거부한다.

## 3. 후보 입력·준비 계약

입력 레코드 `CASFCandidateRecord` 필드:

- `candidate_id`, `target_id` (`1gpk`만 허용)
- `molecule`: 명시적 H 포함 37 원자 RDKit Mol(conformer 필수); `REBUILD_H_FROM_HEAVY`에서는 heavy-only 18 원자도 허용
- `rev7_mapping_sha256`, `rev7_proposal_sha256` (optional, default `None`)
- `casf_file_sha256`
- `preparation_policy` (default `PRESERVE_EXPLICIT_H`)
- `expected_heavy_atom_count` (`18`), `expected_hydrogen_atom_count` (`19`), `expected_total_atom_count` (`37`), `expected_heavy_atom_order`, `expected_element_counts`, `expected_net_charge` (`+1`)

`prepare_ligand(record)` 순서:

1. 레코드 타입·target·SHA 형식·conformer 검증, finite 좌표 검증(`NONFINITE_COORDINATE`)
2. 정책별 입력 검증:
   - `PRESERVE_EXPLICIT_H`: 총 37/18 heavy/19 H, 조성 C15H19N2O, explicit H 존재 확인. 없으면 `EXPLICIT_HYDROGEN_MISSING`
   - `REBUILD_H_FROM_HEAVY`: 37 원자(19 H) 또는 18 heavy-only 입력 허용. heavy-only가 아닌 경우 H를 strip한 뒤 재구성 경로로 진입
3. 복사본 sanitize
4. heavy atom graph 검증(`validate_bond_graph` 사용), atom 수·원소 순서·원소 조성·net formal charge 기대값 비교, H-heavy parent mapping 검증
5. 정책 실행:
   - PRESERVE: 원본 37 원자 좌표/순서 및 H parent mapping을 그대로 보존하고 geometry 게이트 검증. 실패 시 자동 재생성하지 않고 abort
   - REBUILD: strip된 heavy-only Mol에 `AddHs(addCoords=True)` 적용. heavy atom 순서/결합/charge 불변, heavy 좌표 bit-identical 확인
6. H를 포함한 topology/charge/atom typing digest 계산, `hydrogen_geometry` 게이트 통과
7. immutable `PreparedLigandRecord` 반환

`PreparedLigandRecord` 주요 필드: `contract`, `candidate_id`, `target_id`, `rev7_mapping_sha256`, `rev7_proposal_sha256`, `preparation_policy`, `molecule`, `heavy_atom_count`, `hydrogen_count`, `atom_count`, `heavy_atom_order`, `atom_order`, `expected_heavy_atom_count`, `expected_hydrogen_atom_count`, `expected_total_atom_count`, `expected_heavy_atom_order`, `expected_element_counts`, `expected_net_charge`, `formal_charges`, `total_formal_charge`, `charge_model`(`formal-charge/1.0.0`), `heavy_topology_sha256`, `topology_sha256`, `charge_sha256`, `atom_typing_sha256`, `source_coordinate_sha256`, `prepared_coordinate_sha256`, `heavy_coordinates_sha256_before`, `heavy_coordinates_sha256_after`, `hydrogen_parent_map`, `hydrogen_parent_map_sha256`, `raw_coordinates`, `prepared_coordinates`, `raw_atom_order`, `prepared_atom_order`, `prepared_ligand_sha256`, `coordinate_tolerance_angstrom`(`0.0`), 정책 필드(`sanitization_policy`, `hydrogen_policy`, `protonation_policy`, `charge_policy`, `atom_typing_contract`).

### Digest / atom typing 정의

- canonical JSON: key 정렬, 공백 없는 UTF-8 JSON, SHA-256 hex. 모든 digest는 결정적이다.
- heavy topology: `TOPOLOGY_CONTRACT="r7-sf1a-ligand-topology/1.0.0"` 아래 heavy atom element/formal charge와 heavy-heavy bond graph를 canonical JSON으로 hash.
- full topology: H 포함 전 원자·결합 graph hash.
- charge: `CHARGE_CONTRACT="r7-sf1a-formal-charge/1.0.0"`, `charge_model="formal-charge/1.0.0"`, 원자별 formal charge와 합계.
- atom typing: `ATOM_TYPING_CONTRACT="r7-sf1a-atom-typing/1.0.0"` 아래 원자별 `index, element, formal_charge, aromatic, degree, total_valence, hybridization, radical_electrons`.
- H parent mapping: `HYDROGEN_PARENT_MAP_CONTRACT="r7-sf1a-hydrogen-parent-map/1.0.0"` 아래 각 H의 heavy parent atom index/원소.
- 정책 문자열: `SANITIZATION_POLICY="rdkit-sanitize-fail-closed/1.0.0"`, `HYDROGEN_POLICY="r7-sf1a-addhs-geometry-gate/1.0.0"`, `PROTONATION_POLICY="r7-sf1a-explicit-formal-charge/1.0.0"`, `CHARGE_POLICY="r7-sf1a-formal-charge-only/1.0.0"`.
- H geometry 상수: `HYDROGEN_BOND_TOLERANCE_ANGSTROM=0.10`, `HYDROGEN_ANGLE_TOLERANCE_DEGREES=12.0`, `HYDROGEN_MINIMUM_CONTACT_ANGSTROM=1.20`.

`verify_prepared_ligand(prepared)`는 기록된 digest·순서·charge·typing·H parent mapping·coordinate evidence·정책·H geometry를 재계산해 변조를 거부한다. `verify_heavy_atom_invariance(source, prepared)`는 원본 heavy 원소 순서와 heavy 좌표가 bit-identical인지 boolean으로 반환한다.

## 4. 공통 receptor / pocket / reference 계약

`ReceptorInput(target_id="1gpk", molecule, pocket_atom_indices)` → `prepare_common_receptor(...)`.

- receptor는 sanitize 후 atom 수·좌표 불변이어야 하며, pocket 인덱스는 0-based, 엄격 증가, 중복 없음, 비어 있지 않아야 한다(`POCKET_INVALID`).
- receptor fingerprint: `RECEPTOR_FINGERPRINT_CONTRACT="r7-sf1a-receptor-fingerprint/1.0.0"` 아래 target, topology digest, coordinate digest, atom count, heavy atom count.
- pocket 정의: `POCKET_CONTRACT="r7-sf1a-pocket-definition/1.0.0"` 아래 target, `pocket_universe="ATOM"`, pocket 인덱스 목록, receptor system digest.
- `pocket_universe`는 **`ATOM`**이다. 실제 1gpk 후보 64 PRIMARY rows도 ATOM-universe 좌표계를 전제로 하며, receptor/pocket 입력은 반드시 같은 atom universe를 사용해야 한다.
- `expected_receptor_system_sha256` / `expected_pocket_definition_sha256`를 주면 불일치 시 `RECEPTOR_SHA_MISMATCH` / `POCKET_SHA_MISMATCH`로 거부한다.
- `default_1gpk_reference()`는 위 reference 고정값을 반환한다. `build_common_target(receptor, reference)`는 reference가 필수(없으면 `REFERENCE_MISSING`)이고 target 일치·reference 필드를 검증한 뒤 `reference_sha256`, `target_contract_sha256`을 가진 immutable `CommonTargetRecord`를 만든다. `verify_common_target`은 재계산 비교로 변조를 거부한다.
- 실제 frozen complex에서 common receptor를 구성할 때 Mol1 pocket은 **진단 전용**으로만 보관한다. Mol0은 반드시 ligand여야 하며, runner는 Mol1을 ligand로 사용하지 않는다.
- receptor에는 H를 추가하지 않는다.

## 5. 후보 결속 (binding)

`bind_candidates(prepared_candidates, common_target=..., candidate_set=..., proposal_sha256_by_candidate=None)`:

- `common_target` 필수(reference/pocket 결속). target 불일치 거부.
- 목록은 정확히 승인된 4개여야 한다: 비어 있음/누락 → `CANDIDATE_MISSING`, 중복 → `DUPLICATE_CANDIDATE`, 미승인 → `CANDIDATE_NOT_APPROVED`, 순서 불일치 → `CANDIDATE_ORDER_MISMATCH`.
- 각 후보는 `verify_prepared_ligand`를 통과해야 한다.
- mapping SHA가 REV7 pin과 다르면 `REV7_MAPPING_SHA_MISMATCH`; CASF 파일 SHA가 동결 pin과 다르면 `CASF_FILE_SHA_MISMATCH`.
- REV7 proposal SHA는 pin/override가 **없으면** 검증하지 않는다(`None` 정상). 호출자가 값을 명시했거나 prepared 레코드에 값이 있으면 일치해야 하며 다르면 `REV7_PROPOSAL_SHA_MISMATCH`. 기본 pin 집합은 `rev7_proposal_sha256=None`이며 `approved_candidate_set_with_proposals(...)`는 optional 명시 고정용일 뿐 필수가 아니다.
- heavy atom 수가 pin과 다르면 `ATOM_COUNT_MISMATCH`.
- 반환 `BoundPreparationSet`은 `candidate_set`, `common_target`, 4개 prepared 후보, `bindings`(후보별 candidate_set/selection/mapping/proposal/target 계약 SHA, CASF file SHA, topology/charge/typing/coordinate SHA, atom 수), `digest_sha256`을 포함한다.
- `docking_proposal_fingerprint(bound_set)`는 `DOCKING_PROPOSAL_FINGERPRINT_CONTRACT="r7-sf1a-docking-proposal-fingerprint/1.0.0"`으로 결속 완료 후 최초 생성한다.

## 6. 요청서(preflight) 계약

`preflight_preparation_request(candidate_set=None)`은 **파일 I/O 없이** `PreparationRequestDescriptor`를 반환한다.

- `status="PENDING_APPROVAL"`, `execution_status="HOLD"`, `region="static-dry-run"`
- `evaluator_budget_used=0`, `evaluator_calls_allowed=0`, `evaluator_global_calls_at_authoring=104`, `evaluator_global_calls_after_contract=104`
- `file_loading=False`, `molecule_preparation_executed=False`, `scorer_called=False`, `approval_required=True`
- `candidates`: 4개 후보별 `candidate_id`, mapping/SHA, `casf_file_sha256`, heavy/H/total atom 수, `preparation_policy=PRESERVE_EXPLICIT_H`, `action="CONVERT_APPROVED_CASF_CANDIDATE_TO_LIGAND_SYSTEM"`, `status="HOLD_REAL_INPUT_LOADING"`
- `required_inputs`: `approved_selection`, `rev7_population_rows`, `rev7_rows`(REQUIRED_FOR_APPROVAL, SHA=`0a8d7bc2…91a`), 후보별 `casf_candidate_input`(4개, role `explicit_hydrogen_ligand_input`, status `REQUIRED_FOR_APPROVAL`, 각 CASF SHA), `common_receptor_atom_universe`, `reference_ligand`, `preparation_approval`
- `refusal_reasons`: `REAL_1GPK_INPUT_LOADING_HOLD`, `REAL_MOLECULE_PREPARATION_HOLD`, `EVALUATOR_CALLS_NOT_AUTHORIZED_THIS_CONTRACT`, `PREPARATION_APPROVAL_MISSING` (REV7 proposal 관련 거부 사유 없음)
- `sha_fields`: 후보집합/selection/selection 파일/population rows/reference mapping·key/frame SHA, REV7 rows SHA, 후보별 CASF/mapping SHA, expected atom 수/charge, `preparation_policy`, `rev7_proposal_sha256_required=false`.
- `to_json()`은 canonical JSON, `from_json()`은 재구성 및 canonical 재검증을 한다.

## 7. 실행 러너 계약 (`r7_1gpk_preparation_runner.py`)

Wave 8에서 실행기/CLI 계약이 확장되었다. 상세 필드/CLI/stop policy는
`docs/r7/R7-SF-1A-PREPARATION-RUNNER.md`를 따른다.

- `SF1AApprovalArtifact.status` 기본값은 **`PENDING`**이다. 실행에는 정확히
  `APPROVED`가 필요하며, `APPROVAL_NOT_APPROVED`로 거부한다.
- 승인에는 비어 있지 않은 `approval_nonce`, `approval_message_id`, `claim_path`,
  `issued_at`/`expires_at`(ISO-8601 timezone 또는 epoch, `issued < expires`)이
  필요하다. 만료/미도래/공백 nonce/잘못된 timestamp는 fail-closed.
- 승인은 loader/provider/runner/policy 문서의 source SHA-256과 후보별 CASF/mapping
  SHA를 pin한다. 파일 누락은 `SOURCE_FILE_MISSING`, 불일치는 `SOURCE_SHA_MISMATCH`.
- CLI는 승인 파일 **바이트** SHA-256(`--approval-sha256`)을 먼저 검증하고, status/
  nonce/timestamp/claim binding/source pin/의존성 순으로 검사한다. 승인 파일의
  SHA가 다르면 `APPROVAL_INVALID`로 로드 전에 거부한다.
- `FileSingleUseClaim`은 `O_CREAT|O_EXCL`로 한 번만 생성되며, 승인 digest/nonce를
  기록한다. 같은 승인은 출력 디렉터리를 바꿔도 `CLAIM_ALREADY_CONSUMED`; 승인에
  결속되지 않은 claim 경로는 `APPROVAL_INVALID`(내부 `CLAIM_PATH_MISMATCH`).
- 격리 seam: `CASFTwoMolTuple(candidate_id, file_sha256, ligand_molecule,
  pocket_molecule)`. Mol0은 ligand, Mol1은 pocket 진단 전용이며 역할 위반은
  `LIGAND_ROLE_INVALID`/`POCKET_ROLE_INVALID`. 기본 `BlockedRealCASFLoader`와
  `BlockedFrozenComplexProvider`는 항상 `REAL_CASF_LOADING_BLOCKED`를 발생시킨다.
- `preflight_runner(approval, binding_inputs=..., claim_path=..., output_dir=...)`는
  승인/binding/claim/출력 디렉터리를 확인하고 `PreflightResult(ready, refusals)`를
  반환한다. Agent A 파일이 없으면 `SOURCE_FILE_MISSING`으로 fail-closed 한다.
- stop policy: 입력 SHA 불일치·런타임/격리 불일치·영속화/reload 실패·리소스 초과는
  **전체 실행 중단**. 개별 후보의 H 기하/준비 실패는 그 후보만 `FAILED`로 기록하고
  나머지를 계속한다. 자동 retry/regeneration은 없다. 중단 시 남은 후보는
  `NOT_RUN`이고 input SHA 중단처럼 로드 전 실패면 성공/실패 행을 꾸며내지 않는다.
- 리소스: wall 300 s, `RLIMIT_AS` 4 GiB(관측 peak RSS와 별도 지표). 승인 필드로
  더 작은 상한을 지정할 수 있다. `SF1AResourceLimit`은 주입 가능한 clock/memory
  reader를 지원한다. 초과 시 `RESOURCE_LIMIT_EXCEEDED`, 남은 후보 `NOT_RUN`.
- SF-1A는 `build_common_target`/`bind_candidates`/`docking_proposal_fingerprint`를
  호출하지 않는다. 완료(`COMPLETED`) 결과는 `preparation_binding_sha256`
  (`r7-sf1a-preparation-binding/1.0.0`)으로 prepared ligand/receptor/reference
  digest만 결속하며 fingerprint 필드는 없다. `PARTIAL`/`FAILED`/`ABORTED`는
  binding을 `null`로 남겨 부분 산출물이 SF-1B 입력으로 오인되지 않게 한다.
- 산출물: `result.json`, `candidate_arrays/<candidate_id>.json`,
  `receptor_reference.json`, `failure_ledger.json`, `claim_receipt.json`. 후보별
  원본/준비 좌표·배열 SHA·status/failure를 기록하고 reload 시 JSON/배열 SHA와
  카운트/status/preparation binding을 재검증한다. 실패 시
  `RELOAD_VERIFICATION_FAILED`로 성공을 반환하지 않는다.
- 채점 차단: `assert_scorer_blocked()`는 항상 `SCORER_CALL_BLOCKED`를 발생시키고,
  결과 `scorer_status="BLOCKED"`, `scorer_called=false`, evaluator 호출 전/후 104.
  CLI/러너는 scorer/`score_pose`를 import/호출하지 않는다.

## 8. 오류 코드 (`PreparationError.code`)

| 코드 | 의미 |
| --- | --- |
| `ATOM_COUNT_MISMATCH` | heavy/H/total atom 수 기대값/pin 불일치 |
| `ATOM_ORDER_MISMATCH` | 원자 원소 순서 불일치 |
| `ATOM_TYPING_MISMATCH` | atom typing 기록/재계산 불일치 |
| `CANDIDATE_INVALID` | 후보 레코드 타입/시퀀스 오류 |
| `CANDIDATE_MISSING` | 후보 누락/빈 목록 |
| `CANDIDATE_NOT_APPROVED` | 승인 허용 id 아님 |
| `CANDIDATE_ORDER_MISMATCH` | 승인 순서와 다름 |
| `CASF_FILE_SHA_MISMATCH` | 동결 CASF 파일 SHA 불일치/누락 |
| `CHARGE_MISMATCH` | net/원자 formal charge 불일치 또는 기록 변조 |
| `DUPLICATE_CANDIDATE` | 중복 candidate_id |
| `ELEMENT_COMPOSITION_MISMATCH` | 원소 조성 기대값 불일치 |
| `EXPLICIT_HYDROGEN_INPUT` | 정책상 허용되지 않는 explicit H 입력 |
| `EXPLICIT_HYDROGEN_MISSING` | PRESERVE 정책에서 explicit H/37 원자 입력 누락 |
| `HEAVY_ATOM_COORDINATE_CHANGED` | 준비/sanitize 중 heavy 좌표 변경 |
| `HYDROGEN_ADDITION_FAILED` | AddHs 실패 |
| `HYDROGEN_GEOMETRY_INVALID` | 기존 H geometry 게이트 실패 |
| `HYDROGEN_PARENT_MAP_INVALID` | H-heavy parent mapping 누락/변조 |
| `INVALID_FIELD` | 필드/타입/검증 오류 |
| `INVALID_HEAVY_ATOM_GRAPH` | heavy bond graph 검증 실패 |
| `INVALID_MOLECULE` | Mol 아님/빈 원자/dummy |
| `INVALID_SHA256` | SHA 형식 오류 |
| `MISSING_CONFORMER` | conformer 없음 |
| `NONFINITE_COORDINATE` | NaN/Inf 좌표 |
| `POCKET_INVALID` | pocket 인덱스 오류 |
| `POCKET_SHA_MISMATCH` | pocket digest 기대값 불일치 |
| `PREPARATION_POLICY_INVALID` | 알 수 없는 준비 정책 |
| `RADICAL_UNSUPPORTED` | radical 원자 존재 |
| `RDKIT_UNAVAILABLE` | RDKit import 실패 |
| `RECEPTOR_SHA_MISMATCH` | receptor system digest 기대값 불일치 |
| `REFERENCE_MISMATCH` | reference 필드/target 불일치 |
| `REFERENCE_MISSING` | reference 또는 common target 누락 |
| `REV7_MAPPING_SHA_MISMATCH` | REV7 mapping SHA 불일치 |
| `REV7_PROPOSAL_SHA_MISMATCH` | 호출자가 명시한 REV7 proposal SHA 불일치 |
| `REV7_ROWS_SHA_MISMATCH` | REV7 결과 TSV SHA 불일치/누락 |
| `SANITIZATION_FAILED` | RDKit sanitization 실패 |
| `SOURCE_COORDINATE_CHANGED` | 원본 좌표 digest 기대값 불일치 |
| `TARGET_ID_MISMATCH` | target 불일치(`1gpk` 외) |
| `TOPOLOGY_MISMATCH` | 결합 topology/원자 수 변조 |
| `UNSUPPORTED_ELEMENT` | 허용되지 않는 원소 |

레거시 호환 상수 `REV7_PROPOSAL_SHA_MISSING`은 남아 있지만 새 기본 경로는 proposal SHA를 요구하지 않는다.

러너 전용 코드: `APPROVAL_MISSING`, `APPROVAL_NOT_APPROVED`, `APPROVAL_INVALID`,
`APPROVAL_EXPIRED`, `BINDING_INPUT_MISSING`, `CASF_TUPLE_INVALID`,
`CLAIM_ALREADY_CONSUMED`, `CLAIM_REQUIRED`, `CLAIM_PATH_MISMATCH`(내부적으로
`APPROVAL_INVALID`), `EVALUATOR_BUDGET_MISMATCH`, `FRAME_COMPLEX_SHA_MISMATCH`,
`FRAME_FREEZE_SHA_MISMATCH`, `LIGAND_ROLE_INVALID`, `OUTPUT_DIR_NOT_EMPTY`,
`OUTPUT_DIR_REQUIRED`, `PERSISTENCE_FAILED`, `POCKET_ROLE_INVALID`,
`PREPARATION_POLICY_MISMATCH`, `REAL_CASF_LOADING_BLOCKED`,
`REFERENCE_MAPPING_SHA_MISMATCH`, `RELOAD_VERIFICATION_FAILED`,
`RESOURCE_LIMIT_EXCEEDED`, `RESOURCE_METRICS_UNAVAILABLE`, `SCORER_CALL_BLOCKED`,
`SOURCE_FILE_MISSING`, `SOURCE_SHA_MISMATCH`.

## 9. 6YQW methyl H 회귀와 검증

6YQW GA-20에서 관측된 좌표/기하 이상(비정상적으로 가까운 H···H, 잘못된 C–H 배치)을 합성 regression으로 재현한다.

- `test_6yqw_methyl_h_hydrogen_clash_regression`: 합성 methyl 유도체의 H 두 개 사이 H···H 간격을 비정상적으로 좁혀 `HYDROGEN_GEOMETRY_INVALID` 거부 확인.
- `test_6yqw_methyl_h_bond_geometry_regression`: 합성 methyl의 C–H 결합 길이를 비정상 값으로 변형해 동일 게이트로 거부 확인.
- H geometry는 자체 구현 대신 `hydrogen_geometry.validate_hydrogen_geometry`를 재사용한다.
- 잘못된 H 기하는 자동 재생성하지 않고 abort하며 입력 Mol을 변이하지 않는다.

정적 검증(2026-12-15, worktree r6):

- `python3 -m pytest tests/unit/test_r7_1gpk_preparation.py tests/unit/test_r7_1gpk_preparation_runner.py` → **40 passed**
- `ruff check ...` → **All checks passed**
- 증거: `r7-evidence/r7-1gpk-prep-w7/` (`pytest.log`, `ruff.log`, `FILE-SHA.tsv`)

## 10. 비범위 / HOLD

- 실제 1gpk CASF 후보 파일·receptor·reference ligand 로드 (HOLD)
- 실제 분자 준비/수소 보존·재구성 실행 (HOLD; 이번 파동은 합성 fixture만 사용)
- 에너지 최소화, docking, scoring, native extension 호출 금지 (이번 계약 evaluator budget 0, 전역 104 유지)
- 부분 전하/force field parameter 부여, tautomer/pH protonation 추정
- `betelgeuze_engine_v2/docking/__init__.py` export 수정(이 계약은 submodule import만 사용)

## 11. Wave 9 계약 보강 — frozen filename·reference identity 분리·격리

### 11.1 Frozen candidate filename 결속

- `FROZEN_CASF_CANDIDATE_FILENAMES = {"1gpk_159": "1gpk_159", ...}` (확장자 없음, 동결 manifest `file` 값 그대로).
- `RealCASFLoader`는 더 이상 suffix를 자동 부가하지 않으며, `candidate_path(candidate_id)`는 frozen filename으로 경로를 결정한다. `1gpk_159.pickle`만 존재하는 경우 fail-closed(자동 탐색/fallback 없음).
- `loader`의 `prevalidate_frozen_casf_candidate_binding`(= `r7_1gpk_casf_loader.prevalidate_candidate_file_binding`)은 candidate_id + filename + SHA를 함께 사전 검증한다.
- 합성 fixture writer `write_synthetic_casf_pickle`도 확장자 없는 frozen filename으로 기록한다(테스트용 명시적 filename override는 frozen map과 일치해야 함).

### 11.2 Reference mapping identity 분리

| 이름 | 의미 | 값/상태 |
| --- | --- | --- |
| `rev7_reference_mapping_sha256` (기존 `5ccb0142…6645`) | 저장된 REV7 원자 대응 결과 digest | 고정, 변경 없음 |
| `reference_mapping_artifact_sha256` | 새 JSON artifact 파일 바이트 SHA-256 | `e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e` |
| `reference_coordinates_sha256` | 실제 reference 좌표 digest | `null` / `PENDING_COORDINATE_BINDING` (승인 준비 전까지 미결속) |
| `frame_complex_sha256` | 동결 complex PDB SHA | `e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08` |

- `FrozenPDBComplexProvider`는 artifact byte SHA를 artifact pin으로 검증하고, artifact 계약(`r7-sf1a-reference-mapping-artifact/1.0.0`) 및 내장 `rev7_reference_mapping_sha256 == 5ccb0142…6645`를 요구한다. 두 SHA를 맞바꾸면 `REFERENCE_MAPPING_SHA_MISMATCH`로 fail-closed.
- artifact는 저장된 REV7 evidence(rows + eligibility rows, 각 SHA pin)와 동결 metadata로만 생성된다:
  `tools/r7/build_sf1a_reference_mapping_artifact.py` (`build_artifact()`, `artifact_bytes()`, `artifact_sha256()`, `--check`, `--print-sha`). 실제 CASF/분자 파일을 읽지 않으며 metadata-only·deterministic이다.
- 실제 reference coordinate 필드는 승인 준비 단계까지 `null`/`PENDING_COORDINATE_BINDING`으로 남는다. 이번 파동은 역사 evidence(`r7-evidence/r7-1a3b-rev7/...`)를 수정하지 않고 새 artifact/evidence만 생성한다.

### 11.3 격리 (bwrap + pinned RDKit runtime)

- `RealCASFLoader.load`는 입력 경로/바이트 접근 **전에** `isolated_pickle_loader.verify_default_identity()`, `assert_runtime_matches(user_site)`, `require_os_isolation()`을 수행한다. bwrap 미가용/런타임 불일치는 `CASF_TUPLE_INVALID`이며 입력을 읽지 않는다.
- 자식 격리 실행은 `isolation="bwrap"`를 강제하며, 자식이 report한 RDKit runtime identity(`inspector_sha256`, `rdkit_init_sha256`, `rdkit_rdchem_so_sha256`)를 pinned runtime과 비교한다.
- 합성 fixture 테스트도 동일한 bwrap 격리 경로를 통과한다. bwrap 격리/식별 pin은 `betelgeuze_engine_v2/docking/isolated_pickle_loader.py`의 기존 계약을 변경하지 않는다.

검증(2026-12-15, worktree r6): `tests/unit/test_r7_1gpk_casf_loader.py`, `test_r7_1gpk_complex_provider.py`, `test_r7_1gpk_preparation.py`, `test_r7_1gpk_reference_identity_w9.py` 대상 pytest 및 ruff; 증거는 `r7-evidence/r7-1gpk-loader-w9/` 참조.
