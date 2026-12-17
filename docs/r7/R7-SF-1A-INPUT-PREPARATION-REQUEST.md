# R7-SF-1A 1gpk 실제 입력 준비 실행 요청서 (REV2)

- 요청 계약: `r7-sf1a-input-preparation-request/2.0.0`
- 준비 계약: `r7-sf1a-input-preparation/2.0.0`
- 요청 상태: **PENDING_APPROVAL**
- 실행 상태: **HOLD**
- 대상: `1gpk`, 승인 후보 4개 (`1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`)
- Evaluator: 이번 계약/요청에서 허용 호출 **0**; 요청 전후 전역 누적 **104 유지**. 실제 채점은 별도 승인 대상이며 이 요청서는 evaluator를 호출하지 않는다.
- 정적 계약서: [`R7-1GPK-PREPARATION-CONTRACT.md`](R7-1GPK-PREPARATION-CONTRACT.md)
- 준비 모듈: `betelgeuze_engine_v2/docking/r7_1gpk_preparation.py`
- 실행 러너 모듈: `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py`
- 테스트: `tests/unit/test_r7_1gpk_preparation.py`, `tests/unit/test_r7_1gpk_preparation_runner.py`

## 1. 요청 요지

R7-1A-2 동결 입력의 실제 1gpk CASF 후보 4개와 reference ligand `1gpk_ligand`는 모두 **명시적 H를 포함한 37 원자**다(18 heavy + 19 H, C15H19N2O, net formal charge +1). 이전 요청서의 heavy-only 가정과 REV7 proposal SHA hard requirement는 실입력 구조와 맞지 않으므로 REV2에서 다음과 같이 정정한다.

- 기본 SF-1A 준비 정책은 **`PRESERVE_EXPLICIT_H`**다. 입력의 37 원자 좌표·순서를 그대로 보존하고 기하를 검증하며, H를 제거/재생성하지 않는다.
- **`REBUILD_H_FROM_HEAVY`**는 별도 비교 실행을 위한 **명시적 opt-in 전용** 정책이다. explicit-H 입력에서 H를 strip한 뒤 검증된 `hydrogen_geometry` 경로로 재구성한다.
- 실제 REV7 output TSV에는 `mapping_sha256`, `frame_complex_sha256`, `frame_freeze_sha256` 컬럼이 있고 **`rev7_proposal_sha256` 컬럼은 없다**. proposal SHA는 요구하지 않으며 생성/backfill하지 않는다.
- 결속 순서는 **동결 CASF 파일 SHA → REV7 candidate ID + mapping SHA → SF-1A 분자 준비 → prepared ligand/receptor SHA → SF-1B 공통 context → `DockingProposal` fingerprint 최초 생성 → SF-1C scoring 승인**이다.

이 요청서는 **preflight/실행 승인 요청**이다. 현재 저장소의 러너는 합성 fixture로만 검증되었고, 요청서·러너 모두 승인 전 실제 CASF 파일 로드/실제 준비 실행을 거부한다. 실제 실행은 아래 입력·SHA·승인 산출물이 모두 제공된 뒤에만 가능하다.

## 2. 승인 후보와 동결 식별자

| candidate_id | CASF file sha256 | REV7 mapping sha256 | 조성 |
| --- | --- | --- | --- |
| `1gpk_159` | `4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad` | `2f009ea8af34219c9432a2ee965617600e84b811f276c7b6b1ff93d2570dd0b4` | 37 atoms = 18 heavy + 19 H, C15H19N2O, +1 |
| `1gpk_182` | `c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038` | `82edaf39883b51890b53bbd56277a23d1dc50b5b8309e72130ce2663bde0424f` | 37 atoms = 18 heavy + 19 H, C15H19N2O, +1 |
| `1gpk_194` | `7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72` | `3163bc79687c292fbe78c81b216a458c9b220fe51b77131d827f6ba8c72a4967` | 37 atoms = 18 heavy + 19 H, C15H19N2O, +1 |
| `1gpk_231` | `747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe` | `e626e7a6dd364b67f36471b072cf16600658fd3f074e2f1d86a275bf4edb402e` | 37 atoms = 18 heavy + 19 H, C15H19N2O, +1 |

Reference ligand: key `HUP:A:1540 `, CASF file sha256 `48613c7f493e0a8d575d7545009b7fdae577ee568aece4aee9f1a277b111f72d`. 실제 `1gpk_ligand` CASF 입력도 37 원자(18 heavy + 19 H) explicit-H이며, frozen frame의 reference mapping/identity는 18 heavy atom 기준(heavy-only reference molecule)이다. reference mapping sha256 `5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645`.

- `candidate_set_sha256`: `948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489`
- `selection_sha256`: `cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd`
- `selection.json` file sha256: `5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996`
- REV7 population rows sha256 (`r7-evidence/r7-1a3b-rev7/selection/eligibility.rows.tsv`): `21cde3350d29b6dff4b69cf6a27a2b45fb7fd6560d0d0242dda7e1b5947e9a18`
- REV7 results TSV sha256 (`r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv`): `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a`
- frame complex sha256: `e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08`
- frame freeze sha256: `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30`
- reference frame contract: `r7-1b6-frame-evidence/1.0.0`, `CARTESIAN_FROZEN_COMPLEX`

REV7 proposal SHA는 기본 pin에서 `None`이 정상이며, 없는 경우 `REV7_PROPOSAL_SHA_MISSING` 같은 거부를 발생시키지 않는다. 호출자가 proposal SHA를 명시적으로 제출한 경우에만 prepared 후보/override와 대칭 검증한다.

## 3. 승인 시 제공해야 하는 정확한 입력

| kind | role | 경로/식별자 | 요구 SHA/상태 |
| --- | --- | --- | --- |
| `approved_selection` | selection contract | `r7-evidence/r7-sf-1-selection/selection.json` | file sha `5b282ffc…d996`; `STATIC_PINNED_NOT_RELOADED` |
| `rev7_population_rows` | population manifest | `r7-evidence/r7-1a3b-rev7/selection/eligibility.rows.tsv` | sha `21cde335…7e9a18`; `STATIC_PINNED_NOT_RELOADED` |
| `rev7_rows` | candidate reference rows | `r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv` | sha `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a`; `REQUIRED_FOR_APPROVAL` |
| 후보별 `casf_candidate_input` (4건) | `explicit_hydrogen_ligand_input` | 동결 R7-1A-2 CASF 경로(요청서에는 기록하지 않음) | 파일 sha256 = 위 CASF SHA(각 후보); explicit H 37 원자 입력; `REQUIRED_FOR_APPROVAL` |
| `common_receptor_atom_universe` | receptor and pocket | 1gpk receptor ATOM-universe 파일 + pocket 인덱스/정의 | 경로 + sha256, frame complex SHA와 결속, `HOLD_REAL_INPUT_LOADING` |
| `reference_ligand` | reference ligand and frame | 승인된 reference ligand 파일 | 경로 + sha256, mapping sha `5ccb0142…6645`와 결속, `HOLD_REAL_INPUT_LOADING` |
| `preparation_approval` | real input and preparation authorization | `SF1AApprovalArtifact` 또는 승인 기록 | 필수 (`REQUIRED`) |

추가로 승인 시 제출·고정:

- `SF1AApprovalArtifact`: `approval_id`, `status="APPROVED"`, target `1gpk`, `preparation_policy`(기본 `PRESERVE_EXPLICIT_H`), candidate IDs 순서, 후보별 CASF/mapping SHA, REV7 rows SHA, frame complex/frame freeze/reference mapping/candidate set/selection/selection file SHA, evaluator 카운터(전역 104, 이번 허용 0)
- 승인 실행 범위: 4개 후보 준비만 허용. scorer/minimization/docking은 별도 승인이며 이 요청서 범위 밖
- receptor pocket 정의(0-based atom indices, 엄격 증가·중복 없음) 및 검증용 `expected_receptor_system_sha256`, `expected_pocket_definition_sha256`(권장)

폐쇄 조건(preflight `refusal_reasons`):

- `REAL_1GPK_INPUT_LOADING_HOLD`
- `REAL_MOLECULE_PREPARATION_HOLD`
- `EVALUATOR_CALLS_NOT_AUTHORIZED_THIS_CONTRACT`
- `PREPARATION_APPROVAL_MISSING`

## 4. Preflight와 승인 게이팅

- 모듈 preflight `preflight_preparation_request(candidate_set=None)`은 파일 I/O 없이 `PreparationRequestDescriptor`를 반환한다: `status=PENDING_APPROVAL`, `execution_status=HOLD`, `evaluator_budget_used=0`, `file_loading=False`, `molecule_preparation_executed=False`, `scorer_called=False`, `approval_required=True`, 후보별 policy=`PRESERVE_EXPLICIT_H`.
- 러너 preflight `preflight_runner(approval, binding_inputs=..., claim_path=..., output_dir=...)`는 승인 산출물·결속 입력·claim 경로·비어 있는 출력 디렉터리를 검사한다. 승인 또는 binding inputs가 없으면 `ready=False`이며 실행은 `APPROVAL_MISSING`/`BINDING_INPUT_MISSING`으로 거부된다.
- 기본 `BlockedRealCASFLoader`와 `BlockedFrozenComplexProvider`는 실제 입력 로드를 항상 `REAL_CASF_LOADING_BLOCKED`로 차단한다. 이번 파동은 합성 fixture만 사용한다.
- 승인 산출물이 있어도 claim은 **입력 로드/준비보다 먼저** 단일 사용으로 소비된다. 같은 claim 파일의 재실행은 `CLAIM_ALREADY_CONSUMED`로 거부된다.
- 출력 디렉터리가 비어 있지 않으면 `OUTPUT_DIR_NOT_EMPTY`로 거부된다.

## 5. 승인 후 실행 순서 (결속 순서 고정)

1. 동결 selection/REV7 population rows/REV7 results TSV/CASF 파일 SHA를 `verify_frozen_binding_pins`와 승인 산출물로 대조한다.
2. 격리된 CASF 2-Mol tuple 로더로 후보별 입력을 로드한다. **Mol0은 ligand, Mol1은 pocket 진단 전용**이며 Mol1을 ligand로 사용하지 않는다. tuple의 candidate ID와 파일 SHA가 승인 값과 다르면 후보 실패로 회계한다.
3. frozen 1gpk complex에서 공통 receptor를 구성하고 pocket 인덱스를 검증하며, reference ligand(H 없는 18 heavy)를 결속해 `CommonTargetRecord`를 만든다.
4. 각 후보에 `prepare_ligand(record)`를 **승인된 정책으로** 실행한다:
   - `PRESERVE_EXPLICIT_H`: 37/18/19 원자, C15H19N2O, +1, 결합 그래프·전체 좌표·원자 순서 보존, H-heavy parent mapping, 기존 H geometry 게이트. 실패 시 자동 재생성 없이 abort
   - `REBUILD_H_FROM_HEAVY`: H strip 후 검증된 경로로 재구성. heavy 좌표 bit-identical(0.0 Å), H geometry 게이트. 실패 시 자동 수리 없음
5. prepared ligand/receptor SHA와 canonical evidence SHA를 계산·기록하고, 결속 전 `verify_prepared_ligand`·`verify_receptor_record`·`verify_common_target`으로 변조를 검증한다.
6. 4개 후보 모두 완료된 경우에만 `bind_candidates`로 candidate set/common target에 결속하고, **그 다음에** `docking_proposal_fingerprint`를 최초 생성한다. 실패 후보가 있으면 fingerprint를 만들지 않는다.
7. 후보별 실패는 `failure_ledger.json`에 기록하고(성공 후보가 있으면 `PARTIAL`, 전부 실패면 `FAILED`), 자동 재시도·재생성·fallback은 없다.
8. 성공 시에도 evaluator/scorer는 호출하지 않는다(`scorer_status="BLOCKED"`, `scorer_called=false`, 전역 104 유지). SF-1C 채점은 별도 승인 후에만 수행한다.

## 6. 출력 산출물

- `candidate_arrays/<candidate_id>.json`: `raw_coordinates`, `prepared_coordinates`, `raw_atom_order`, `prepared_atom_order`, `preparation_policy`, CASF/mapping SHA, `hydrogen_parent_map`, `prepared_ligand_sha256`, `evidence_sha256`, `reload_verified`. PRESERVE 정책에서는 raw/prepared 좌표·순서가 동일해야 한다.
- `receptor_reference.json`: receptor/reference raw 및 prepared coordinates/SHA, pocket atom indices/definition SHA, reference mapping SHA, `evidence_sha256`.
- `failure_ledger.json`: `attempted_count`/`completed_count`/`failed_count`, 후보별 `failures`(candidate_id, error_code, message, stage), `no_automatic_regeneration=true`.
- `claim_receipt.json`, `result.json`(result SHA 포함, reload 재검증).

모든 산출물은 reload 후 canonical SHA와 원자 매핑을 다시 검증한다.

## 7. 수락 검사 (acceptance checks)

정적 단계(현재 완료, 합성 fixture만):

- [x] `python3 -m pytest tests/unit/test_r7_1gpk_preparation.py tests/unit/test_r7_1gpk_preparation_runner.py` → **40 passed** (prep 33 + runner 7)
- [x] `ruff check betelgeuze_engine_v2/docking/r7_1gpk_preparation.py betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py tests/unit/test_r7_1gpk_preparation.py tests/unit/test_r7_1gpk_preparation_runner.py` → **All checks passed**
- [x] preflight descriptor: `status=PENDING_APPROVAL`, `execution_status=HOLD`, evaluator 0/104, no proposal-SHA requirement
- [x] 37 원자 synthetic fixture: PRESERVE explicit-H 수용, heavy-only PRESERVE 거부, REBUILD opt-in 재구성, 이중 H 추가 금지
- [x] 좌표·원자 순서·조성·charge·bond graph·H parent mapping 변조 거부, source/prepared coordinate evidence 변조 거부
- [x] 6YQW methyl-H 결합 길이/H···H clash 회귀, 잘못된 H geometry 자동 재생성 없음
- [x] REV7 proposal SHA 없음이 정상이며 backfill 없음; CASF/mapping/REV7 TSV SHA 누락·불일치 거부
- [x] 러너 preflight/승인 gating, 후보별 failure accounting, single-use claim, 스코어러 차단
- [x] evaluator 호출 0, 전역 104 유지; 실제 CASF 로드/NativeScorerV1/최소화/도킹 0회
- [x] 증거 번들 `r7-evidence/r7-1gpk-prep-w7/` (`pytest.log`, `ruff.log`, `FILE-SHA.tsv`) 및 validator 통과

승인 후 실제 입력 단계에서 확인할 항목:

- [ ] 실제 입력 파일 sha256이 승인 값과 일치하고, 파일 로드 외 부작용이 없음
- [ ] 4개 후보 모두 37 원자(18 heavy + 19 H), C15H19N2O, net formal charge +1이며 원자 순서·좌표가 보존됨
- [ ] H-heavy parent mapping과 기존 hydrogen_geometry 게이트 통과(자동 재생성 없음)
- [ ] 1gpk 64 PRIMARY rows와 동일한 **ATOM-universe** receptor/pocket 사용 확인
- [ ] Mol0 ligand / Mol1 pocket 진단 전용 역할 확인, runner binding digest·proposal fingerprint가 승인 기록과 일치
- [ ] evaluator 호출 0회 유지(누적 104); 채점은 별도 SF-1C 승인 후에만 수행

## 8. HOLD 선언

**실제 1gpk 파일 로드 및 실제 분자 준비는 HOLD 상태다.** 이 문서와 모듈은 승인 전까지 합성 입력만 사용하며, 승인 없이 실제 CASF/PDB/SDF 입력을 읽거나 분자 준비·최소화·도킹·채점을 실행하지 않는다. 승인 시 위 3절의 입력·SHA·`SF1AApprovalArtifact`와 명시적 실행 승인이 필요하다.
