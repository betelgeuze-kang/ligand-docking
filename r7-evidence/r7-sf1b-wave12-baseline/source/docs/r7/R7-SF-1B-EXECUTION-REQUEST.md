# SF-1B 공통 context·proposal 동결 실행 요청서 초안 (MAIN, Wave 8) — `PENDING_APPROVAL / HOLD`

이 문서는 **승인 artifact가 아니다.** 승인 전까지 SF-1B 변환·context 생성·proposal
identity 생성을 실제 입력으로 실행하지 않는다. Evaluator 호출 **0회**(누적 104회
유지). NativeScorerV1 호출·도킹·최소화·production 활성화 금지.

## 1. 단계 정의

| 단계 | 입력 | 신규 evaluator | 산출물 |
|---|---|---|---|
| SF-1A | 격리 CASF 후보 4개 + 동결 complex/reference | 0 | prepared ligand ×4, 공통 receptor, pocket, reference binding, `preparation_binding_sha256` |
| **SF-1B (본 문서)** | SF-1A 완료 artifact | **0** | `AllAtomSystem` ×5(ligand 4 + receptor), authenticated common context, 후보별 proposal identity, worker 입력 serialization dry-run |
| SF-1C | SF-1B artifact | 4 | 실제 native scoring |

SF-1B는 점수를 생성하지 않으며 `DockingProposal` 검색 공간/제품 proposal fingerprint
중 어느 것도 **SF-1A에서 생성하지 않는다**. `docking_proposal_fingerprint` 최초
생성은 본 단계(`candidate_proposal_identities`)에서 1회 수행된다.

## 2. 입력 결속 (SF-1A 산출물, 값은 SF-1A 승인·실행 후 확정)

- SF-1A 준비 계약: `r7-sf1a-input-preparation/2.0.0`
- SF-1A 결속 계약: `r7-sf1a-bound-candidate-set/2.0.0`
- 후보 순서(고정): `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`
- 대상: `1gpk`
- 준비 정책: `PRESERVE_EXPLICIT_H` (37 atoms = 18 heavy + 19 H, C15H19N2O)
- 동결 입력 SHA (REV7/동결 manifest 기준):
  - frozen complex PDB: `e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08`
  - frame freeze: `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30`
  - REV7 결과 TSV: `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a`
  - reference mapping: `5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645`
- SF-1A 완료 artifacts (값은 실행 후 채움):
  - prepared ligand SHA ×4 (각 `prepared_coordinate_sha256`, `topology_sha256`, `charge_sha256`, `atom_count`)
  - 공통 receptor SHA (`receptor_system_sha256`, `receptor_coordinates_sha256`, `pocket_definition_sha256`)
  - `common_target_sha256`, `bound_set_digest_sha256`
  - `preparation_binding_sha256` (SF-1A contract `r7-sf1a-preparation-binding/1.0.0`)
- 본 문서의 SHA/경로는 SF-1A 실행 승인 시 확정 작성한다. 값을 사후 backfill하지 않는다.

## 3. 실행 범위 (승인 시)

1. SF-1A artifact SHA·계약·후보 순서 검증 (불일치 시 즉시 중단).
2. `prepared_ligand_to_all_atom_system` ×4, `receptor_to_all_atom_system` ×1.
3. `build_authenticated_context(bound, receptor_system, ligand_systems)` — context digest 생성.
4. `candidate_proposal_identities(bound, context)` — DockingProposal fingerprint 최초 생성
   및 후보별 identity 결속.
5. worker 입력 serialization dry-run — `score`/`terms` 필드 부재, 후보 순서, JSON
   roundtrip 검증.
6. 결과·digest manifest 저장 및 재로딩·SHA 검증.

승인 시 허용 입력: SF-1A 완료 artifact만. 실제 CASF 재로드·재준비는 이 단계에서
수행하지 않는다.

## 4. 중단 조건

- SF-1A artifact SHA/계약 불일치 → **전체 즉시 중단**
- 후보 순서·topology·charge·atom count 불일치 → **전체 즉시 중단**
- receptor/reference 교체 또는 좌표 변조 → **전체 즉시 중단**
- serialization 금지 필드/roundtrip 실패 → **전체 즉시 중단**
- scorer 또는 native extension 호출 시도 → **실행 전 차단(진입점 없음)**

## 5. 승인 상태

- SF-1B 구현: `ACCEPTED_STATIC` (Wave 8 MAIN, synthetic only)
- SF-1B 실제 실행: **HOLD / PENDING_APPROVAL**
- SF-1C 실제 native scoring 4회: **HOLD**
- SF-2 비교 8회: **HOLD**
- production 기본 활성화: **HOLD**
- 커밋·병합·푸시: **HOLD**

## 6. Wave 11 REV — SF-1B 실행 요청 세부 (`PENDING_APPROVAL / HOLD`)

> **상태: PENDING_APPROVAL / HOLD.** 이 절은 Wave 8 초안을 삭제하거나 대체하지 않고 Wave 11의
> 실행 요청 세부를 추가한다. 두 절이 상충하는 실행 세부는 이 절을 따른다. Wave 11에서는 실제
> SF-1B 실행을 수행하지 않았고, 정적 준비와 synthetic 테스트만 수행했다. 승인 전까지 아래 명령을
> 실행하지 않는다. Evaluator 호출 **0회**(누적 **104회** 유지). Scoring·docking·최소화·production
> 활성화 금지.

### 6.1 입력: SF-1A 저장 artifact만 소비

SF-1B의 실행 입력은 아래 SF-1A 저장 artifact 디렉터리 **하나뿐**이다.

- 실행 입력: `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/`
- 원본 CASF/PDB/SDF/pickle 입력 재열람 금지. SF-1A 재준비·재실행 금지.
- SF-1B 승인 실행은 이 디렉터리의 저장 artifact를 `load_sf1a_run(run_dir)`로 **1회** 읽어
  재구성하며, 원본 CASF 입력을 다시 읽는 경로를 사용하지 않는다.

필수 입력과 확인 항목:

1. `artifact_manifest.json`이 존재하고 SF-1A manifest 계약
   `r7-sf1a-artifact-manifest/1.0.0`, store 계약 `r7-sf1a-artifact-store/1.0.0`을 따른다.
2. manifest가 `complete: true`, `status: COMPLETED`이고 대상은 `1gpk`, 후보 순서는
   `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`으로 고정된다. `counts`는 required 4,
   completed 4, failed 0, not_run 0이어야 한다.
3. 승인·claim·실패 원장 참조가 manifest에 모두 있다.
   - 승인: `approval_file_sha256`, `run_identity.approval_sha256`, `approval.json`
   - claim: `claim_receipt_file_sha256`, `run_identity.claim_sha256`, `claim_receipt.json`
   - 실패 원장: `failure_ledger_file_sha256`, `failure_ledger_digest_sha256`,
     `failure_ledger.json`(실패 기록이 없고 manifest의 failed count와 일치해야 함)
   - 결과: `result_file_sha256`, `result_sha256`, `result.json`
   - 위 값은 **manifest에 기록된 값을 그대로** 사용하며, 문서에 나중에 backfill하지 않는다.
     canonical payload digest와 raw 파일 SHA는 서로 다른 필드이므로 동등 비교하지 않는다.
4. 후보별 prepared ligand artifact 4개(각 topology/coordinate/charge/atom count 포함), 공통
   receptor record, reference record가 manifest에 결속되어야 한다. 후보 atom count는 37
   (heavy 18, explicit H 19), reference ligand atom/heavy count는 18이다.
5. 참조 리간드는 `HUP:A:1540`이다. 소스 상수는 끝에 공백 1칸이 있는
   `REFERENCE_LIGAND_KEY = "HUP:A:1540 "`이므로 정확히 그 문자열을 사용한다. Reference
   mapping SHA는 `5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645`이다.
6. SF-1A 준비 정책은 `r7-sf1a-preserve-explicit-h/1.0.0`으로 고정된다.
7. Wave 11 정적 확인 시점의 `artifact_manifest.json` SHA256은
   `2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3`이다. 실행 시
   이 값은 reentry 출력의 `source_manifest_sha256`에 자동 기록된다. manifest가 바뀌면 이
   요청의 전제가 깨진 것이므로 실행을 중단한다.

주의: Wave 11 정적 readiness 검사는 manifest 스키마·파일 존재·메타데이터만 검사하며 저장
payload의 전체 SHA를 재검증하지 않는다. 실제 실행 시 `load_sf1a_run`이 manifest와 artifact의
전체 무결성을 검증한다. 정적 readiness `READY`는 실행 승인이나 전체 무결성 검증을 대체하지 않는다.

### 6.2 정확한 실행 진입점 (소스에 존재하는 것만 사용)

CLI 진입점은 `tools/r7/run_sf1b_prepared_reentry.py`이며 reentry 계약은
`r7-sf1b-reentry/1.0.0`이다. 승인 시 정확히 아래 형태로 실행한다. 출력 경로
`r7-evidence/r7-sf1b-1gpk-001/reentry.json`은 **아직 생성되지 않은 예정 경로**이며, 승인된
새 경로로 확정한다.

```bash
python3 tools/r7/run_sf1b_prepared_reentry.py \
  --run-dir r7-evidence/r7-sf1a-1gpk-001/sf1a-run \
  --out r7-evidence/r7-sf1b-1gpk-001/reentry.json \
  --expected-target 1gpk \
  --expected-candidates 1gpk_159,1gpk_182,1gpk_194,1gpk_231
```

- 성공 시 exit 0. `ReentryError` 또는 기타 오류는 stderr에 `CODE: message`를 출력하고 exit 2.
- `--out`이 이미 존재하면 `OUTPUT_EXISTS`로 거부한다(덮어쓰기 금지). 출력은 임시 파일에 쓴 뒤
  atomic replace한다.
- CLI 자체에는 별도의 SF-1B 승인 artifact를 검사하는 gate가 없다. 따라서 **승인은 프로세스
  전제조건**이며, 승인 없이 이 명령을 실행하지 않는다.
- `--expected-candidates`는 쉼표로 구분한 고정 순서 여부를 검사한다.

내부 API(모두 현재 소스에 존재):

- `tools/r7/run_sf1b_prepared_reentry.py`:
  `build_reentry(run_dir, *, expected_target=None, expected_candidates=None) -> dict`.
- `betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py`:
  `load_sf1a_run(run_dir)` — 저장 artifact 로딩 1회.
- `betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py`:
  `prepared_ligand_to_all_atom_system(record)`(후보 4회),
  `receptor_to_all_atom_system(record)`(공통 receptor 1회),
  `rdkit_molecule_to_all_atom_system(...)`(reference 1회; `source_format="sf1a_reference_artifact"`,
  `residue_name="REF"`, `chain_id="A"`, `hetero=True`),
  `build_authenticated_context(*, bound, receptor_system, ligand_systems, reference_system,
  reference_coordinates_sha256) -> AuthenticatedContext`(1회),
  `candidate_proposal_identities(*, bound, context) -> dict[str, str]`(1회, 후보 4개),
  `dry_run_worker_serialization(payload_builder, *, expected_candidates=None) -> dict`.
- `betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py`:
  `build_prepared_run_context(*, bound, receptor_system, ligand_systems, reference_system,
  reference_coordinates_sha256, expected_candidates=None) -> PreparedRunContext`.

현재 소스 pin(변경 금지):

| 항목 | 값 |
|---|---|
| SF-1B context 계약 | `r7-sf1b-prepared-context/1.1.0` |
| All-atom 변환 계약 | `r7-sf1b-prepared-all-atom-conversion/1.0.0` |
| 후보 proposal binding 계약 | `r7-sf1b-candidate-proposal-binding/1.0.0` |
| worker serialization dry-run 계약 | `r7-sf1b-worker-serialization-dry-run/1.0.0` |
| prepared-run-context 계약 | `r7-sf1b-prepared-run-context/1.0.0` |
| native worker request 계약 | `r7-sf1b-native-worker-request/1.0.0` |
| SF-1B 승인 상태 pin | `HOLD` |
| evaluator 호출 | 이 단계 0 / 누적 104 |

### 6.3 실행 범위와 순서

1. `load_sf1a_run`으로 SF-1A 저장 artifact를 1회 로드한다. target·후보 순서·bound set 결속을
   검증하고 불일치 시 중단한다.
2. 후보별 `AllAtomSystem` 4개(prepared ligand), 공통 `AllAtomSystem` receptor 1개, reference
   `AllAtomSystem` 1개를 만든다. **공통 receptor context는 정확히 1회만 생성**하고 후보별로
   재생성하지 않는다.
3. `build_authenticated_context`로 공통 context를 1회 생성한다. 후보별로 context를 재생성하지
   않는다. context 계약은 `r7-sf1b-prepared-context/1.1.0`이다.
4. `candidate_proposal_identities`로 4개 후보의 proposal identity를 1회 생성한다. 결과는 고정
   후보 순서의 `(candidate_id, 64-hex identity_sha256)`이며, `docking_proposal_fingerprint`와
   authenticated context digest에 결속된다. SF-1A에는 이 proposal identity가 저장되어 있지 않다.
5. worker request를 구성해 `dry_run_worker_serialization`만 수행한다. `score`, `scores`,
   `total_score`, `parent_score`, `inherited_score`, `native_score`, `score_terms`, `terms`
   같은 scoring 필드가 없어야 하고, 고정 후보 순서와 JSON roundtrip을 검증한다. 이 단계는
   native worker를 호출하지 않는다.
6. 검증·serialization이 모두 성공한 경우에만 결과 JSON을 atomic write한다. 실패 시 부분 출력을
   만들지 않는다.
7. SF-1C는 이 결과와 SF-1A artifact만 소비한다. SF-1B는 SF-1C의 scoring을 대신 수행하지 않는다.

금지: NativeScorerV1/scorer 호출, native extension 호출, docking·최소화, 생산 기본값 변경,
SF-1C scoring, SF-2 비교, 커밋·병합·푸시. evaluator 호출은 **0회**(누적 104 유지)이다.

### 6.4 산출물 — SF-1C가 소비할 것

승인된 `--out` JSON은 SF-1B의 최종 산출물이며 SF-1C가 소비한다. 주요 top-level 필드는 다음과
같다.

- `contract`: `r7-sf1b-reentry/1.0.0`
- `target_id`: `1gpk`
- `context`: SF-1B 공통 context. `contract`( `r7-sf1b-prepared-context/1.1.0`),
  `receptor_system_sha256`, `receptor_coordinates_sha256`, `pocket_definition_sha256`,
  `reference_sha256`, `reference_coordinates_sha256`, `reference_identity_sha256`,
  `common_target_sha256`, `bound_set_digest_sha256`, `candidate_bindings`(후보 순서의
  `[candidate_id, topology_sha256, charge_sha256]`), `receptor_identity_sha256`,
  `ligand_system_sha256`, `artifact_sha256`.
- `proposal_identities`: 고정 순서의 `[[candidate_id, identity_sha256], ...]` 4개. SF-1C는 이
  identity를 재계산·변경하지 않는다.
- `worker_dry_run`: `contract` `r7-sf1b-worker-serialization-dry-run/1.0.0`, 후보 id 목록,
  request SHA, serialized byte 수. `scorer_called: false`, `evaluator_calls: 0`.
- `source_manifest_sha256`: 입력 manifest의 SHA256.
- `artifact_digests`: `receptor_system_sha256`, `receptor_coordinates_sha256`,
  `reference_coordinates_sha256`, `reference_mapping_sha256`.
- `scorer_called: false`, `evaluator_calls: 0`, `status: PREPARED_CONTEXT_ONLY`.

SF-1C는 이 context·proposal identity·artifact digest를 그대로 사용해야 하며, SF-1B 승인 범위
밖에서 context를 새로 만들거나 후보 순서를 바꾸지 않는다. SF-1C의 native scoring 4회는 별도
승인 대상이며 이 문서의 승인 범위가 아니다. Wave 11의 정적 준비 JSON
(`r7-evidence/r7-sf1b-wave11/readiness.json`)은 SF-1B 산출물이 아니며 SF-1C 입력이 아니다.

### 6.5 실패 처리

- 사전조건 실패, artifact 로드 실패, manifest/target/candidate/approval/claim/failure-ledger
  참조 불일치, source pin 불일치, readiness `FAILED`, 출력 경로 존재 시 실행하지 않고 중단한다.
- 실행 중 `ReentryError`(예: `TARGET_MISMATCH`, `CANDIDATE_MISMATCH`, `BOUND_SET_MISMATCH`,
  `OUTPUT_EXISTS`, `REENTRY_LOAD_FAILED`)나 `SF1BContextError`(`SF1B_CONTEXT_INPUT_INVALID`,
  `SF1B_CONVERSION_MISMATCH`, `SF1B_BINDING_MISMATCH`, `SF1B_WORKER_SERIALIZATION_INVALID`)가
  발생하면 exit 2로 종료하고 성공 출력으로 취급하지 않는다.
- 실패 시 원본 CASF 입력을 다시 읽거나 scorer/native 호출로 우회하지 않는다. 자동 재시도·fallback·
  출력 덮어쓰기를 금지한다.
- 현재 소스에는 SF-1B 전용 failure-ledger writer가 없다. 실패는 exit code·stderr·운영 기록에
  남기고, 성공 산출 디렉터리에 부분 JSON이나 `.tmp`를 최종 산출물로 남기지 않는다. 재시도가
  필요하면 새 승인과 새 출력 경로를 받는다. SF-1A failure ledger는 입력 참조로 검증한다.

### 6.6 실행 전제조건 (모두 충족해야 함)

1. **명시적 승인**: SF-1B 실제 실행, 정확한 CLI 명령, 입력 run-dir, 출력 경로, 금지 범위,
   evaluator 0회(누적 104)를 포함한 리뷰 승인이 있다. CLI에는 SF-1B 승인 gate가 없으므로
   승인 없이 실행하지 않는다.
2. **SF-1A artifact**: 입력 run-dir가 존재하고 `artifact_manifest.json`이 complete·COMPLETED·
   target/candidate/policy/reference pin과 일치한다. Wave 11 readiness가 `READY`여야 한다.
   ```bash
   python3 tools/r7/check_sf1b_readiness.py \
     --run-dir r7-evidence/r7-sf1a-1gpk-001/sf1a-run \
     --json-out r7-evidence/r7-sf1b-wave11/readiness.json
   ```
3. **참조 결속**: approval/claim/failure ledger/result 참조가 manifest에 존재하고, 실제 파일이
   manifest의 `file_digests`와 일치하며, 실패 원장이 failed 0과 모순되지 않는다.
4. **출력 경로**: `--out`이 아직 존재하지 않는다. 기존 파일이 있으면 덮어쓰지 않는다.
5. **소스 고정**: 이 절의 source pin과 계약이 현재 소스와 일치하고, Wave 11 readiness의 source
   검사가 통과한다. 생산 기본값·scorer·native extension은 변경되지 않았다.
6. **격리**: 실행 명령에는 SF-1A artifact 경로만 전달된다. 원본 CASF/PDB/SDF/pickle 경로,
   scorer/native 옵션은 전달하지 않는다.
7. **호출 예산**: 이 단계 evaluator 호출 0회, 누적 104회 유지. SF-1C의 4회는 별도 승인 전까지
   실행하지 않는다.

### 6.7 중단 조건

- 위 6.6의 전제조건 중 하나라도 실패 또는 미확인 → **실행 중단(HOLD 유지)**.
- manifest가 complete가 아니거나 `status != COMPLETED`, target/candidate 순서/policy/reference
  key 불일치, approval/claim/failure-ledger/result 참조 누락 또는 불일치 → **중단**.
- SF-1A artifact의 payload SHA·파일 크기 검증 실패, `load_sf1a_run` 오류 → **중단**.
- receptor·reference 교체, 좌표·topology·charge·provenance 변조 → **중단**.
- 공통 receptor context가 1회를 초과해 생성되거나 후보별로 재생성됨 → **중단**.
- proposal identity가 4개 고정 후보 순서와 다르거나 64-hex가 아님 → **중단**.
- worker serialization에 금지 scoring 필드가 있거나 후보 순서/JSON roundtrip 검증 실패 → **중단**.
- scorer·NativeScorerV1·native extension 호출 시도, 원본 CASF 입력 열람 시도 → **즉시 차단·중단**.
- 출력 경로가 이미 존재 → **`OUTPUT_EXISTS`로 중단**(덮어쓰기 금지).
- 성공 산출물에 `scorer_called=true` 또는 `evaluator_calls != 0`이 나타남 → **산출물 폐기·중단**.
- SF-1C scoring 또는 docking/최소화가 이 단계에서 시도됨 → **중단**.

### 6.8 Wave 11 정적 준비 상태

- Wave 11 정적 readiness 결과: **READY**(소스 pin/계약, SF-1A artifact 스키마, native worker 차단
  정적 확인). 근거: `r7-evidence/r7-sf1b-wave11/readiness.json`.
- 정적 검사는 synthetic fixture와 read-only schema 검사만 수행했으며 실제 CASF/PDB/SDF/pickle
  입력을 열지 않았고, scorer/native extension을 호출하지 않았다.
- 실제 SF-1B 실행: **HOLD / PENDING_APPROVAL**.
- SF-1C native scoring 4회: **HOLD**. SF-2 비교 8회: **HOLD**. production 기본 활성화:
  **HOLD**. 커밋·병합·푸시: **HOLD**.
- evaluator 호출: 이 단계 **0회**, 누적 **104회** 유지.
