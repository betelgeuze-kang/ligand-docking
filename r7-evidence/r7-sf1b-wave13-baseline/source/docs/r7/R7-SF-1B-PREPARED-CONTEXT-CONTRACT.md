# R7-SF-1B 준비 완료 artifact → 공통 context 계약 (MAIN, Wave 8)

계약 구현: `betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py`
테스트: `tests/unit/test_r7_sf1b_prepared_context.py` (synthetic only)

이 단계는 SF-1A가 생성한 prepared ligand/receptor/reference 결속 결과를
제품 `AllAtomSystem`과 인증된 common context로 변환한다. **실제 scorer 호출,
NativeScorerV1 import, docking search, minimization, DockingProposal 검색 공간
동결은 이 모듈 범위가 아니다.** evaluator 호출 0회(누적 104회 유지).

## 1. 계약 상수

| 상수 | 값 | 의미 |
|---|---|---|
| `CONTEXT_CONTRACT` | `r7-sf1b-prepared-context/1.0.0` | 공통 context artifact 계약 |
| `CONVERSION_CONTRACT` | `r7-sf1b-prepared-all-atom-conversion/1.0.0` | RDKit Mol → AllAtomSystem 변환 계약 |
| `PROPOSAL_BINDING_CONTRACT` | `r7-sf1b-candidate-proposal-binding/1.0.0` | 후보별 proposal identity 결속 계약 |
| `DRY_RUN_CONTRACT` | `r7-sf1b-worker-serialization-dry-run/1.0.0` | native worker 입력 직렬화 dry-run 계약 |
| `SF1B_APPROVAL_STATUS` | `HOLD` | 승인 전 (요청서는 별도 문서) |

오류 코드: `SF1B_CONTEXT_INPUT_INVALID`, `SF1B_CONVERSION_MISMATCH`,
`SF1B_BINDING_MISMATCH`, `SF1B_WORKER_SERIALIZATION_INVALID`. 모두 `SF1BContextError`
(`ValueError` 하위)로 fail-closed. 하위 검증의 `PreparationError`도 그대로 전파한다.

## 2. 변환 계약

`rdkit_molecule_to_all_atom_system(molecule, *, system_id, provenance, residue_name="LIG", chain_id="L", hetero=True)`

- 원자 순서 1:1 보존. `Atom.index`는 RDKit atom index와 동일.
- 좌표는 `coordinates[0]` (torch.float64, Å). conformer가 없으면 `SF1B_CONVERSION_MISMATCH`.
- residue grouping: PDB residue info가 있으면 `(chain, seq, insertion, resname)`별,
  없으면 단일 residue.
- bond endpoint는 `atom_i < atom_j` 정렬. bond order/aromatic 보존.
- `provenance.source_digest_verified=True`, `source_sha256`은 SF-1A 준비 좌표 SHA.
- `chemistry_validated=False`, `scientifically_validated=False`, `product_qualified=False`
  (SF-1B는 검증하지 않는다).

`prepared_ligand_to_all_atom_system(record)`:
1. `prep.verify_prepared_ligand(record)` (전체 재계산 검증)
2. atom 수·원소 순서·`prepared_coordinate_sha256` 재대조
3. 변환 후 AllAtomSystem 반환

`receptor_to_all_atom_system(record)`:
1. `prep.verify_receptor_record(record)`
2. atom 수·좌표 SHA 재대조
3. 변환 후 AllAtomSystem 반환

record tamper(좌표·SHA·원소 순서)는 `PreparationError` 또는 `SF1BContextError`로 거절된다.

## 3. 인증 공통 context (`AuthenticatedContext`)

`build_authenticated_context(bound=BoundPreparationSet, receptor_system=AllAtomSystem,
ligand_systems=Mapping[candidate_id, AllAtomSystem]) -> AuthenticatedContext`

검증:
- `bound`는 `BoundPreparationSet`이고 `bound.contract == r7-sf1a-bound-candidate-set/2.0.0`,
  `bound.target_id == "1gpk"` (SF-1A 결속 그대로).
- `receptor_system.atom_count == bound.common_target.receptor.receptor_atom_count`.
- 후보/binding 1:1 id 일치, ligand system 존재 및 atom count 일치.
- `bound.digest_sha256` 재사용 (context는 bound digest에 결속).

포함 필드:
`contract`, `target_id`, `receptor_system_sha256` (= bound 기록값),
`receptor_coordinates_sha256`, `pocket_definition_sha256`, `reference_sha256`,
`common_target_sha256`, `bound_set_digest_sha256`,
`candidate_bindings = [(candidate_id, topology_sha256, charge_sha256)]`,
`receptor_identity_sha256 = canonical_system_sha256(receptor_system)`,
`ligand_system_sha256 = [(candidate_id, canonical_system_sha256(system))]`,
`artifact_sha256 = sha256(canonical JSON(위 필드 + bindings + identity))`.

=> receptor/ligand System을 교체하면 `artifact_sha256`이 달라진다(동일 후보 id/atom
수여도 swap 탐지). 점수·proposal 정보는 포함하지 않는다.

## 4. 후보별 proposal identity (SF-1B 최초 생성 지점)

`candidate_proposal_identities(bound=bound, context=context) -> {candidate_id: sha256}`

- `context.bound_set_digest_sha256 == bound.digest_sha256` 확인, 후보 순서 일치 확인.
- **DockingProposal fingerprint는 여기서 최초로 생성**한다:
  `prep.docking_proposal_fingerprint(bound)` (SF-1A 결과에는 존재하지 않음, REV7
  proposal SHA도 요구/backfill하지 않음).
- 후보별 identity = sha256(canonical JSON{
  contract, candidate_id, docking_proposal_fingerprint_sha256,
  authenticated_context_sha256, topology_sha256, charge_sha256,
  prepared_ligand_sha256, atom_count, heavy_atom_count }).
- `docking_proposal_fingerprint_sha256`는 SF-1A receipt나 후보 record에 쓰이지 않는다.

## 5. Worker 입력 serialization dry-run

`dry_run_worker_serialization(payload_builder, *, expected_candidates=None) -> dict`

- `payload_builder()` 결과는 strict JSON mapping이어야 함.
- 재귀적으로 금지 키(`score`, `scores`, `total_score`, `parent_score`,
  `inherited_score`, `native_score`, `score_terms`, `terms`)를 거절.
- NaN/Inf, JSON roundtrip 불일치, 빈 목록, 중복 candidate id, 64-hex가 아닌
  `proposal_identity_sha256`을 거절.
- 후보 순서가 `expected_candidates`와 다르면 거절.
- 반환: `contract`, `candidate_ids`, `request_sha256`, `serialized_bytes`,
  `scorer_called=False`, `evaluator_calls=0`. **scorer/worker를 호출하지 않는다.**

## 6. 경계 (이 단계에서 하지 않는 것)

- 실제 CASF 로드/분자 준비 (SF-1A 승인 대기)
- NativeScorerV1 또는 mock scorer 호출, score 생성
- native worker 프로세스 실행 (Wave 7 worker는 static/accepted)
- docking search, minimization, production 활성화

SF-1B 실제 실행은 SF-1A 준비 완료 artifact(후보 4개 prepared records + 공통 receptor
+ reference binding + `preparation_binding_sha256`)가 존재하고 별도 승인이
발급된 후에만 가능하다. 승인 요청 초안은 `R7-SF-1B-EXECUTION-REQUEST.md` 참조.

## 7. Wave 10 addendum — prepared-artifact reentry

- 입력: SF-1A `sf1a-run/` (`artifact_manifest.json` complete + `receptor/`, `reference/`,
  `ligands/<candidate_id>/`의 `topology.json`/`coordinates.npy`/`record.json`).
  원본 CASF/PDB/SDF는 열지 않는다.
- `r7_sf1a_artifact_store.load_sf1a_run(run_dir)`가 manifest SHA와 파일별 artifact SHA를
  검증하고 record/molecule을 재구성한다. incomplete manifest는
  `ARTIFACT_MANIFEST_INCOMPLETE`로 거절된다.
- `tools/r7/run_sf1b_prepared_reentry.py --run-dir <sf1a-run> --out <reentry.json>`
  계약 `r7-sf1b-reentry/1.0.0`:
  `context`(`AuthenticatedContext.to_dict()`), `proposal_identities`,
  `worker_dry_run`, `scorer_called=false`, `evaluator_calls=0`,
  `status=PREPARED_CONTEXT_ONLY`. 실패 시 exit 2, `--out` 미생성.
- `rdkit_molecule_to_all_atom_system`은 원자에 PDB residue info가 있으면 PDB residue
  name을 보존하고, 없을 때만 fallback residue_name을 사용한다.
- build_authenticated_context는 receptor/reference 좌표·topology·charge·provenance·
  residue identity를 모두 대조한다.
