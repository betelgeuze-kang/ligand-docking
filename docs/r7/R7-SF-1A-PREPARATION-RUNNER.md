# R7-SF-1A 준비 실행기·CLI 계약 (Wave 8/9)

- 상태: **PENDING_APPROVAL / HOLD** — 이 문서는 승인서가 아니며 실제 1gpk 입력 로드,
  분자 준비, 최소화, 도킹, 채점은 승인 전까지 실행하지 않는다.
- 모듈: `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py`
- CLI: `tools/r7/run_sf1a_preparation.py`
- 테스트: `tests/unit/test_r7_1gpk_preparation_runner.py`,
  `tests/unit/test_r7_1gpk_runner_w8.py`
- Evaluator: SF-1A 호출 상한 **0회**, 작도 시점 누적 **104회** 유지.
  `NativeScorerV1`, native extension, `score_pose`는 import/호출하지 않는다.

## 1. 범위와 경계

SF-1A는 4개 승인 후보(`1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`)의
ligand/receptor/reference 준비 산출물만 만든다. SF-1B의 common target,
`docking_proposal_fingerprint`, 후보 결속(`build_common_target`/`bind_candidates`)은
이 실행기의 호출 경로에 존재하지 않는다. 다른 모듈이 그 helper를 계속 import할 수
있도록 모듈 자체는 유지하지만, 러너는 이를 호출하지 않고 결과에 fingerprint 필드도
쓰지 않는다.

SF-1A 결과가 결속하는 것은 준비 산출물뿐이다.

- `contract = "r7-sf1a-preparation-runner/1.0.0"`
- `preparation_binding_sha256`: `r7-sf1a-preparation-binding/1.0.0` canonical payload의
  SHA-256. prepared ligand SHA, receptor/reference 좌표 SHA, reference mapping,
  approval id, policy, 후보별 CASF/mapping pin, 준비 정책을 포함한다. **전체 4개
  후보가 완료된 `COMPLETED` 결과에서만 발행**하며, `PARTIAL`/`FAILED`/`ABORTED`에서는
  `null`이다(fail-closed; 부분 집합을 SF-1B 입력으로 오인하지 않도록).
- `docking_proposal_fingerprint_sha256`, `bound_set_digest_sha256`은 **포함하지 않는다.**

## 2. 승인 artifact (`SF1AApprovalArtifact`)

승인 파일은 외부에서 전달되는 JSON이며, 러너는 파일을 스스로 만들지 않는다.

| 필드 | 필수/기본 | 규칙 |
|---|---|---|
| `approval_id` | 필수 | 비어 있지 않은 문자열 |
| `status` | `PENDING` | 실행에는 정확히 `APPROVED` 필요. `PENDING`/기타 값은 `APPROVAL_NOT_APPROVED` |
| `target_id` | `1gpk` | 고정 target과 일치해야 함 |
| `preparation_policy` | `PRESERVE_EXPLICIT_H` | 승인된 정책만 허용 |
| `candidate_ids` | 4개 고정 | 순서 포함 일치. 누락/중복/순서 변경 거부 |
| `casf_file_sha256_by_candidate` | 고정 pin | 후보별 CASF 파일 SHA. 불일치 시 `CASF_FILE_SHA_MISMATCH` |
| `rev7_mapping_sha256_by_candidate` | 고정 pin | 후보별 REV7 mapping SHA. 불일치 시 `REV7_MAPPING_SHA_MISMATCH` |
| `rev7_rows_sha256` | 고정 pin | REV7 결과 TSV SHA |
| `frame_complex_sha256` | 고정 pin | frozen complex SHA |
| `frame_freeze_sha256` | 고정 pin | frame freeze SHA |
| `reference_mapping_sha256` | 고정 pin | REV7 reference mapping SHA. 레거시 별칭 `rev7_reference_mapping_sha256`는 canonical이 없을 때만 허용 |
| `reference_mapping_artifact_sha256` | 고정 pin | reference mapping artifact SHA. REV7 SHA와 동일하면 `REFERENCE_MAPPING_SHA_MISMATCH` |
| `candidate_set_sha256` | 고정 pin | 승인 후보 집합 SHA |
| `selection_sha256` | 고정 pin | selection SHA |
| `selection_file_sha256` | 고정 pin | selection.json 파일 SHA |
| `evaluator_global_calls_before` | `104` | 104가 아니면 `EVALUATOR_BUDGET_MISMATCH` |
| `evaluator_calls_allowed` | `0` | 0이 아니면 거부 |
| `approval_nonce` | 필수 | 비어 있지 않은 단일 사용 nonce. 공백만 있는 값 거부 |
| `approval_message_id` | 필수 | 비어 있지 않은 승인 메시지 식별자. 공백만 있는 값 거부 |
| `claim_path` | 필수 | 승인에 결속된 claim 경로. CLI `--claim-path`와 정규화 절대경로가 같아야 함 |
| `issued_at`, `expires_at` | 필수 | ISO-8601(timezone 포함) 또는 epoch 초. 파싱 가능해야 하고 `issued_at < expires_at`; 현재 시각이 범위 밖이면 `APPROVAL_EXPIRED`/`APPROVAL_INVALID` |
| `loader_source_sha256` | 필수 pin | `r7_1gpk_casf_loader.py` 파일 SHA |
| `provider_source_sha256` | 필수 pin | `r7_1gpk_complex_provider.py` 파일 SHA |
| `runner_source_sha256` | 필수 pin | 이 러너 파일 SHA |
| `policy_document_sha256` | 필수 pin | `docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md` SHA |
| `wall_time_limit_seconds` | `300` | 승인/정책 상한. 0 이하 또는 300 초과는 거부 |
| `address_space_limit_bytes` | `4294967296` (4 GiB) | `RLIMIT_AS` 상한. 0 이하 또는 4 GiB 초과는 거부 |

`approval_nonce`, `approval_message_id`, `claim_path`, 네 source pin은 기본값이 빈
문자열이므로, 명시적으로 채우지 않은 승인 artifact는 preflight에서 거부된다.
`status` 기본값이 `PENDING`이므로 필드를 생략한 artifact는 실행되지 않는다.

승인 파일 자체의 무결성은 CLI가 `--approval-sha256`으로 별도 검증한다. 이 값은
승인 파일 **바이트**의 SHA-256과 같아야 하며, 불일치/누락 시 로드 전에
`APPROVAL_INVALID`로 닫힌다.

## 3. Preflight와 단일 사용 claim

`preflight_runner(approval, binding_inputs=..., claim_path=..., output_dir=...)`는
파일 로드/분자 준비 전에 다음을 검사한다.

1. 승인 artifact 존재/타입
2. `verify_frozen_bindings`: status, nonce, message id, claim path, timestamp,
   evaluator budget, target/policy/candidate 순서, 모든 frozen SHA pin, resource 상한,
   source pin 필드 형식
3. `verify_source_bindings`: loader/provider/runner/policy 문서의 실제 파일 SHA
4. `verify_claim_path_binding`: 승인 `claim_path`와 인자 claim 경로 일치
5. claim 파일이 이미 존재하지 않음
6. 출력 디렉터리가 없거나 비어 있음

claim은 `FileSingleUseClaim`이 `O_CREAT|O_EXCL`로 원자 생성하며, 파일에는
`approval_id`, 승인 파일 SHA-256, `approval_nonce`, `consumed=true`, claim payload
SHA가 기록된다. 같은 승인(nonce)은 출력 디렉터리를 바꿔도 재사용할 수 없다: 기존 claim
파일이 있으면 `CLAIM_ALREADY_CONSUMED`; 승인에 결속된 경로가 아닌 claim은
`APPROVAL_INVALID`(내부 `CLAIM_PATH_MISMATCH`)로 거부한다. claim 소비는 입력 로드와
분자 준비보다 먼저 일어난다.

Agent A 파일이 아직 없으면 `SOURCE_FILE_MISSING`으로 fail-closed 한다. 이 러너는
Agent A의 loader/provider 파일을 대신 만들어 주지 않는다.

## 4. CLI

```bash
python3 tools/r7/run_sf1a_preparation.py \
  --approval /secure/approval.json \
  --approval-sha256 <64-hex approval file SHA-256> \
  --claim-path /secure/claim.json \
  --output-dir /secure/out \
  --candidate-input-dir /data/1gpk/candidates \
  --complex-pdb /data/1gpk/1gpk_complex.pdb \
  --frame-freeze /data/1gpk/frame-freeze.json \
  --reference-mapping /data/1gpk/reference-mapping.json \
  [--wall-seconds 300.0] [--json] [--synthetic-qa]
```

`--wall-seconds`는 **전체 실행의 supervisor 벽시계 예산**이다. 기본 `300.0`초이며
`0 < wall_seconds <= 300`만 허용하고, 밖의 값/파싱 불가 값은 claim 소비 전에
exit `2`로 거부한다. QA/합성 테스트는 작은 값을 넘길 수 있다.

`--synthetic-qa`는 합성 QA 전용이다. 후보/complex/freeze/reference 파일의 **고정
anchor 비교만** 완화하며, status/nonce/message/claim/timestamp/source pin/단일 사용
claim/리소스/stop policy는 그대로 강제한다. production 기본값은 꺼져 있다.
`SF1A_SYNTHETIC_DELAY_SECONDS`(유한한 음이 아닌 초)는 `--synthetic-qa`가 있을 때만
worker가 후보 처리 전 sleep으로 읽는다. synthetic 경로가 아니면 이 환경변수는
무시된다.

CLI 순서는 다음과 같다.

1. `--approval-sha256`으로 승인 파일 바이트 SHA 검증
2. JSON 파싱 및 `SF1AApprovalArtifact` 재구성
3. status/nonce/message/claim/timestamp/SHA pin 검증
4. claim 경로 결속 및 기존 claim 존재 확인
5. Agent A seam import/존재 확인
6. source file SHA pin 검증
7. 부모 supervisor가 자식 worker 프로세스를 시작해 claim 생성 → preflight → 준비 실행
8. `result.json` 재로딩 및 SHA/배열 재검증

### 4.1 supervisor 기반 전체 실행 (Wave 9)

CLI는 `scorer_resource_supervisor.run_supervised_call`로 자식 프로세스를 실행한다.

- 부모는 `wall_seconds`로 자식 프로세스 그룹 전체를 기다리고, 초과 시 `SIGKILL`로
  그룹을 종료한다. 자식 내부의 clock 검사만으로 300초 상한을 보장하지 않는다.
- 자식은 입력 로드 전에 `RLIMIT_AS=4 GiB`를 실제로 적용하고, 실제 적용된 soft/hard
  한도를 `applied_soft_limit_bytes`/`applied_hard_limit_bytes`,
  `address_space_limit_enforced=true`로 기록한다. 부모/CLI 프로세스에는 절대
  `RLIMIT_AS`를 적용하지 않는다(부모는 OpenMP/numpy/RDKit 라이브러리 매핑으로 이미
  4 GiB를 초과할 수 있다). hard 한도가 무제한이면 `applied_hard_limit_bytes=-1`
  (`RLIM_INFINITY`)로 기록된다. `RLIMIT_AS`는 peak RSS와 다른 지표이며
  `observed_memory_kind="peak_rss"`로 구분한다.
- `run_supervised_call`이 `limits_unavailable`를 반환하거나 자식이 한도를 적용하지
  못하면 입력 로드 전에 exit `8`로 거부한다.
- `result.json`/`progress.json`/`failure_ledger.json`/`claim_receipt.json`은
  claim·preflight·후보 경계에서 원자적으로 `os.replace` 기록된다. supervisor가
  자식을 죽여도 완료 후보와 `NOT_RUN` 후보가 `progress.json`에 남는다.
- timeout/memory_exceeded/crash 시 부모 CLI가 실패 원장과
  `supervisor_failure.json`을 출력 디렉터리에 기록하고 종료 코드 `6`/`7`/`4`를
  반환한다. 기존 `result.json`/claim은 덮어쓰지 않는다.
- `--synthetic-qa`에서도 승인/claim/source/limit 게이트는 동일하다.

Exit code:

| 코드 | 의미 |
|---|---|
| `0` | 성공. 결과/배열 저장 및 reload 검증 완료 |
| `2` | CLI 사용법/인자 오류 (`--wall-seconds` 포함) |
| `3` | 승인/claim/source pin/preflight 거부 (실행 전) |
| `4` | 실행/준비/영속화/reload/의존성/예상 밖 supervisor 실패 (fail-closed) |
| `5` | Agent A seam 모듈 없음/구성 실패 (기존 호환) |
| `6` | supervisor wall timeout (`WALL_TIME_LIMIT_EXCEEDED`) |
| `7` | 자식 memory_exceeded (`MEMORY_LIMIT_EXCEEDED`) |
| `8` | `RLIMIT_AS` 제한 적용 불가 (`ADDRESS_SPACE_LIMIT_UNAVAILABLE`) |

기존 결과 파일이 있는 출력 디렉터리는 덮어쓰지 않으며, 실패 시 부분 성공을
성공으로 보고하지 않는다.

## 5. 중단(stop) 정책

| 상황 | 동작 |
|---|---|
| 승인 불일치/만료/nonce/claim/source pin 불일치 | 로드 전 거부. 산출물 없음 |
| 입력 SHA 불일치(CASF/REV7/frame/reference/source) | **전체 실행 즉시 중단** |
| 런타임/격리 불일치(real seam 차단, source missing, tuple invalid, resource metrics 불가) | **전체 실행 즉시 중단** |
| 개별 후보의 H 기하/준비 실패 | 해당 후보만 `FAILED` 기록, 나머지 후보 계속 |
| 영속화/reload/integrity 실패 | **전체 실행 즉시 중단**. 결과를 성공으로 반환하지 않음 |
| wall/RSS/address-space 초과 | **전체 실행 즉시 중단**. 남은 후보는 `NOT_RUN` |
| 후보 실패 | 자동 재시도/재생성/우회 없음 |

남은 후보는 결과의 `candidates`에 `NOT_RUN`으로 명시되고, 실패/미실행/완료 수가
`attempted_count`/`completed_count`/`failed_count`/`not_run_count`에 일관되게
기록된다. 입력 SHA 불일치처럼 로드 전에 중단된 경우에는 성공/실패 행을 꾸며내지
않는다.

## 6. 리소스

- wall time: 기본 **300초**. 승인 필드 `wall_time_limit_seconds`는 300이어야 하며,
  실행 예산은 CLI `--wall-seconds`(0 < 값 <= 300, 기본 300.0)로 지정된다. 상한은
  부모 supervisor가 OS 레벨 timeout과 프로세스 그룹 kill로 강제한다.
- address space: 기본 **4 GiB**, 자식 프로세스에서 `RLIMIT_AS` 소프트 상한으로
  실제 적용한다. 이는 **관측 RSS와 다른 지표**다.
- 관측 메모리: `peak_rss`(플랫폼에서 읽을 수 있을 때)와 후보별 `peak_rss_bytes`를
  별도 필드로 기록한다. 메트릭을 읽을 수 없으면 `RESOURCE_METRICS_UNAVAILABLE`로
  fail-closed 한다.
- `SF1AResourceLimit`은 주입 가능한 clock/memory reader를 받는다. 테스트는 작은
  한도와 synthetic clock으로 wall 초과와 `RLIMIT_AS` 적용 의미를 검증한다.
- 리소스 초과 시 이미 완료된 후보 산출물은 남지만, 결과 status는 `ABORTED`,
  `abort_code=RESOURCE_LIMIT_EXCEEDED`, 남은 후보는 `NOT_RUN`이다.

## 7. 영속화와 재검증

출력 디렉터리에는 다음이 기록된다.

- `result.json`: runner contract, 승인 id, status/카운트, 후보별 원본/준비 좌표와
  `raw_coordinate_sha256`/`prepared_coordinate_sha256`, 상태/실패 상세,
  receptor/reference SHA, `preparation_binding_sha256`, claim receipt,
  `result_sha256`
- `candidate_arrays/<candidate_id>.json`: 후보별 raw/prepared 좌표 배열, atom order,
  hydrogen parent map, prepared ligand SHA, evidence SHA
- `receptor_reference.json`: receptor/reference 좌표·SHA·pocket 정의
- `progress.json`: claim/후보 경계마다 원자적으로 갱신되는 진행 스냅샷. supervisor
  kill 시 완료 후보와 `NOT_RUN` 후보를 보존한다.
- `failure_ledger.json`: 후보별 실패 원장(`no_automatic_regeneration=true`,
  `no_automatic_retry=true`)
- `supervisor_failure.json`: timeout/memory_exceeded/crash 시 supervisor 상태·종료
  코드·상세를 보존하는 증거(성공 시에는 기록되지 않는다)
- `claim_receipt.json`: 단일 사용 claim 영수증

각 파일은 canonical JSON + SHA로 기록되고, **결과 재로딩 시** result wrapper SHA,
후보별 좌표 배열 SHA, 좌표 개수/원자 수, status/카운트, preparation binding SHA를
재계산해 비교한다. 하나라도 다르면 `RELOAD_VERIFICATION_FAILED`로 실패하며 CLI는
exit 4를 반환한다.

## 8. 결과 스키마 (요약)

`PreparationRunResult`:

`contract`, `approval_id`, `status`(`COMPLETED`/`PARTIAL`/`FAILED`/`ABORTED`),
`preparation_policy`, `attempted_count`, `completed_count`, `failed_count`,
`not_run_count`, `candidate_count`, `candidates`, `failures`,
`receptor_system_sha256`, `receptor_coordinates_sha256`,
`reference_coordinates_sha256`, `reference_mapping_sha256`,
`preparation_binding_sha256`(`COMPLETED`만 64-hex, 그 외 `null`), `claim_receipt`,
`abort_code`, `abort_message`,
`wall_elapsed_seconds`, `wall_time_limit_seconds`, `peak_rss_bytes`,
`address_space_limit_bytes`, `address_space_limit_kind="RLIMIT_AS"`,
`address_space_limit_enforced`, `applied_soft_limit_bytes`,
`applied_hard_limit_bytes`, `observed_memory_kind="peak_rss"`,
`resource_metrics`, `scorer_called=false`,
`scorer_status="BLOCKED"`, `evaluator_calls_before=104`,
`evaluator_calls_after=104`, `output_dir`.

`CandidateExecutionRecord`:

`candidate_id`, `status`, `status_detail`, `casf_file_sha256`,
`rev7_mapping_sha256`, `preparation_policy`, `raw_coordinates`,
`prepared_coordinates`, `raw_coordinate_sha256`, `prepared_coordinate_sha256`,
`raw_atom_order`, `prepared_atom_order`, `hydrogen_parent_map`,
`prepared_ligand_sha256`, `receptor_coordinates_sha256`,
`reference_coordinates_sha256`, `reference_mapping_sha256`,
`wall_elapsed_seconds`, `peak_rss_bytes`, `reload_verified`, `failure`,
`pocket_diagnostics`.

실패 행도 동일한 contract/status/detail 필드를 가지며, 성공 행과 섞여도 스키마가
깨지지 않는다.

## 9. 금지 경로

- scorer/NativeScorerV1/native extension/`score_pose` 호출
- SF-1B `build_common_target`, `bind_candidates`, `docking_proposal_fingerprint`
- 실제 CASF/1gpk 파일 로드(승인 전), 최소화, 도킹
- production 기본값 활성화, 자동 retry, 부분 성공 보고

`assert_scorer_blocked()`는 항상 `SCORER_CALL_BLOCKED`를 발생시키며,
`tests/unit/test_r7_1gpk_runner_w8.py`는 monkeypatch spy와 AST 검사로 이 경로가
호출되지 않음을 확인한다.

## 10. 검증 증거

Wave 8/9 증거는 각각 `r7-evidence/r7-1gpk-runner-w8/`,
`r7-evidence/r7-1gpk-runner-w9/`에 둔다.

- `FILE-SHA.tsv`: 변경/생성 파일 SHA manifest
- `pytest.log`: SF-1A/Wave 8 및 R7 회귀 테스트 로그
- `ruff.log`: `ruff check` + `ruff format --check` 로그
- `NOTES.md`: 범위, 가정, 미해결 사항, Agent A/C/MAIN 인터페이스 메모

## 11. Wave 10 산출물 저장소 addendum

Wave 10부터 러너는 `r7_sf1a_artifact_store`를 통해 완전 재구성용 산출물을 추가
기록한다. 계약·레이아웃·API·실패 회계 상세는
`docs/r7/R7-SF-1A-ARTIFACT-STORE.md`를 따른다.

- 추가 출력: `approval.json`, `artifact_manifest.json`,
  `receptor/{topology.json,coordinates.npy,record.json}`,
  `reference/{topology.json,coordinates.npy,record.json}`,
  `ligands/<candidate_id>/{topology.json,coordinates.npy,record.json}`
- `result.json`에는 기존 스키마를 깨지 않는 opt-in `artifacts` 블록이 추가된다.
- 후보 수준 artifact 저장 실패는 해당 후보를 `FAILED`로 기록하고
  `failure_ledger.json`에 남기며, manifest를 `complete=false`로 기록한다.
  실패한 부분 산출물은 완료 실행으로 인정되지 않으며 SF-1B 로더가 거부한다.
- 기존 승인/claim/result/failure ledger/stop 정책과 SF-1A evaluator 0회 경계는
  그대로 유지된다.
- Wave 10 증거: `r7-evidence/r7-1gpk-artifact-store-w10/`
- 테스트: `tests/unit/test_r7_sf1a_artifact_store.py`
