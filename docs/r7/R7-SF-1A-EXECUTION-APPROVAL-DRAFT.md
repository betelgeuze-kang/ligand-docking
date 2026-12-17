# SF-1A 실제 입력 준비 실행 승인서 초안 REV3 (MAIN, Wave 10) — `PENDING_APPROVAL / HOLD`

> **이 문서는 승인서가 아니다.** `status`는 `PENDING`이며 승인 nonce/message id,
> 발급·만료 시각, claim 경로, source SHA pin은 모두 **미정 placeholder**다.
> 아래 값을 채우고 `APPROVED`로 바꾸는 행위는 별도의 명시적 승인이며, 이 초안은
> 그 승인을 대신하지 않는다. Wave 9 현재 실행 승인은 **없다**(evaluator 0, 누적 104).

이 문서는 **승인 artifact가 아니다**. 승인 전까지 격리 CASF 2-Mol tuple 로드,
분자 준비, 수소 처리, receptor/pocket 생성, reference 결속은 실행하지 않는다.
Evaluator 호출 **0회**(누적 104회 유지). NativeScorerV1 호출·도킹·최소화 금지.

## 1. 범위

| 항목 | 값 |
|---|---|
| 단계 | SF-1A (1gpk 원본 4개 입력 준비) |
| target | `1gpk` |
| 후보 (순서 고정) | `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231` |
| ligand 정책 | `PRESERVE_EXPLICIT_H` (37 atoms = 18 heavy + 19 H, C15H19N2O) |
| receptor 정책 | `docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md` (heavy-only, water/hetero 제외, altloc 결정적 선택, 무이동) |
| 준비 계약 | `docs/r7/R7-1GPK-PREPARATION-CONTRACT.md` (Agent A REV2) |
| 요청 계약 | `docs/r7/R7-SF-1A-INPUT-PREPARATION-REQUEST.md` (Agent A REV2) |
| 실행기 | Agent A SF-1A preparation runner (격리 loader seam, 단일 사용 claim) |
| evaluator 상한 | **0** |
| 산출물 | prepared ligand ×4, 공통 receptor, pocket, reference binding, 후보별 ledger, claim receipt, SHA manifest |
| production 기본 활성화 | 금지 (HOLD) |

## 2. 입력 결속 (frozen)

- 동결 complex PDB SHA-256 (`frame_complex_sha256`): `e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08`
  (448,983 bytes, `1gpk_complex.pdb`)
- frame freeze SHA-256 (`frame_freeze_sha256`): `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30`
- REV7 결과 TSV SHA-256: `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a`
- REV7 population rows SHA-256: `21cde3350d29b6dff4b69cf6a27a2b45fb7fd6560d0d0242dda7e1b5947e9a18`
- selection SHA-256: `cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd`
- candidate_set SHA-256: `948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489`
- 동결 후보 파일명(확장자 없음): `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`
  - `1gpk_159`: `4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad`
  - `1gpk_182`: `c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038`
  - `1gpk_194`: `7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72`
  - `1gpk_231`: `747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe`
  - `1gpk_ligand`: `48613c7f493e0a8d575d7545009b7fdae577ee568aece4aee9f1a277b111f72d`
- reference ligand: `HUP:A:1540 ` (18 heavy atoms)

### Reference identity 분리 (Wave 9 P0-2)

| identity | 값 | 의미 |
|---|---|---|
| `reference_mapping_sha256` (`rev7_reference_mapping_sha256`) | `5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645` | 저장된 REV7 원자 대응 결과 digest (불변) |
| `reference_mapping_artifact_sha256` | `e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e` | 신규 `r7-sf1a-reference-mapping-artifact/1.0.0` JSON 파일 바이트 SHA |
| `reference_coordinates_sha256` | `null` / `PENDING_COORDINATE_BINDING` | 승인 후 준비 단계에서 좌표와 함께 결속 |
| `frame_complex_sha256` | `e4efd937…75d08` | 동결 complex PDB SHA |

후보별 REV7 mapping SHA:
  - `1gpk_159`: `2f009ea8af34219c9432a2ee965617600e84b811f276c7b6b1ff93d2570dd0b4`
  - `1gpk_182`: `82edaf39883b51890b53bbd56277a23d1dc50b5b8309e72130ce2663bde0424f`
  - `1gpk_194`: `3163bc79687c292fbe78c81b216a458c9b220fe51b77131d827f6ba8c72a4967`
  - `1gpk_231`: `e626e7a6dd364b67f36471b072cf16600658fd3f074e2f1d86a275bf4edb402e`

**REV7 proposal SHA는 요구하지 않는다.** REV7은 proposal을 생성한 단계가 아니므로
값을 소급 생성·보충하지 않는다. DockingProposal fingerprint는 SF-1B 공통 context
생성 이후 최초로 만들어진다.

### 참조 mapping artifact

`r7-evidence/r7-1gpk-loader-w9/sf1a-reference-mapping-artifact.json` (파일 SHA
`e7fc564e…a4d9e`)는 저장된 REV7 결과와 동결 metadata만으로 생성되며 실제 좌표
필드는 승인 후 준비 단계에서 결속한다. 생성기:
`tools/r7/build_sf1a_reference_mapping_artifact.py`.

### Wave 9 source · runtime · policy pin 번들

`r7-evidence/r7-parallel-integration-w9/approval-pins.json`에 계산·기록됨
(생성기 `tools/r7/freeze_sf1a_wave9_pins.py`, `complete=true`).

| pin | SHA-256 |
|---|---|
| `loader_source_sha256` | `5a6f7a3f1c3d2b872b00ebf897ef7af43ee6db1612b5f4b67db3611e36501808` |
| `loader_identity_source_sha256` | `d7514e151f2b31a2df6e3acd1d2f32dbdad0611332d72fe5f904985842b8c4ee` |
| `isolated_loader_source_sha256` | `675177d6b2a440444417071954f0e7724a9910d8985be8a292943f4bc3fc4aa3` |
| `provider_source_sha256` | `1e1f2b8c7b7db8508e4409a7b3d4f4f6fee8a14cdad1556abb7e8d103aadc9ac` |
| `preparation_source_sha256` | `9a7c4507ff58d992b7e7f1a5d6de192153e6f6bcf473858e784e450bf2f19918` |
| `runner_source_sha256` | `1ae64a9fad136575450b77589f009a2fd503367943bb0ee6efbed991cdc0e840` |
| `preparation_worker_source_sha256` | `be64140025d7965d78b76796aca59b65f16a7f1a58c78225622599cd21aa3d55` |
| `cli_source_sha256` | `e61fd24fc3ffd7c93c00cca0d903baa7ca0e468d51797b181adb64be5b54e5fe` |
| `supervisor_source_sha256` | `238ade7433cd5a8322d3791fbbfbc9354b2f4fbcd017533b92e79fd53dddb894` |
| `reference_mapping_artifact_builder_sha256` | `b80bc4a4006df3b498e012bd895abfa9078746bff0cd98a45686fcbf6f3c68f7` |
| `policy_document_sha256` | `c631a03cdc46f6f419f3e62ee8194a7eda3140fd25426d7451af74f1b0212119` |
| `preparation_contract_sha256` | `f4f751058354007d14d0788ecc9a5eb426db9ce4ca96de88dca1e3a7439e4979` |
| `request_document_sha256` | `d9c72bdf6f4b16e66dfc7726fa6cbf5a911beccf3f3664f128281f92a00c6933` |
| `input_manifest_sha256` | `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c` |
| `input_files_sha256_tsv_sha256` | `eb018dfabc12c7b52e4a5453fd8e6f93553cfff70bd6d61b9904fba8546694b6` |
| runtime inspector | `33b1a08e0551abd2a7f3c53864782d72df2ce598980165495f6676c9a8bf11a3` |
| RDKit init | `e987eae7024995c10c605b3f101e7e5b49423280578cca2ce703487c4c5bbb82` |
| RDKit rdchem SO | `9727242a39db4bf5d4b4a89d262e2847a509ba8b091bcd5a25321faaf2828cc1` |

### SF-1A → SF-1B 필드 커버리지 감사 (열린 항목)

SF-1A 산출물(`result.json`, `receptor_reference.json`, `candidate_arrays/*.json`)은
현재 SF-1B가 요구하는 `PreparedLigandRecord.molecule`, `ReceptorRecord.molecule`
및 `receptor_topology_sha256`·`receptor_heavy_atom_count`·`receptor_element_counts`·
`pocket_atom_count`·`pocket_universe`·`sanitization_policy`·`target_id`,
`ReferenceLigandRecord` 필드를 포함하지 않는다(감사 도구
`tools/r7/audit_sf1a_sf1b_field_coverage.py`, 문서
`docs/r7/R7-SF1A-SF1B-FIELD-AUDIT.md`). SF-1A 실제 실행은 이 누락과 무관하게
승인 초안 범위이나, SF-1B 실행 전 별도 보정이 필요하다.

## 3. 승인 시 실행 순서 (제안)

1. 승인 artifact 검증 (policy, target, 후보 순서, 모든 SHA, 단일 사용 nonce,
   evaluator=0, 만료 시각).
2. 격리된 CASF 2-Mol tuple loader 호출 — Mol0 ligand 역할, Mol1 pocket 진단 보존.
3. 후보 4개 `PRESERVE_EXPLICIT_H` 준비: 원자 순서·좌표 보존, 원소 조성·결합 graph·
   formal charge·H heavy-parent mapping·기하 검증. 실패 시 해당 후보만 실패로
   기록하고 자동 재생성·fallback 금지.
4. 공통 receptor/reference 준비(정책 §3–§4), 후보 공통 재사용.
5. 원본·준비 완료 좌표 배열과 SHA 저장, 재로딩·SHA·원자 mapping 검증.
6. 후보별 ledger(성공/실패 분모 보존)와 단일 사용 claim receipt 발행.
   scorer 호출 경로는 물리적으로 차단.

## 4. 중단·거절 조건

- 승인 artifact 누락/만료/재사용/필드 mismatch.
- 어떤 SHA도 frozen manifest와 불일치.
- Mol0/Mol1 역할·원자 수·원소 구성·전하·결합 graph 불일치.
- H 기하 검증 실패 또는 예상치 못한 원자 순서/좌표 이동.
- 기존 산출물 존재 또는 동일 claim 재진입.
- 격리 환경/리소스 제한 확보 실패.
- 어떤 실패도 자동 우회(retry/repair/regeneration) 금지.

## 5. 자원

- 격리 프로세스, wall cap 300 s, 주소 공간 상한 4 GiB(`RLIMIT_AS`).
- **peak RSS 관측값은 별도 필드로 기록**하며 `RLIMIT_AS`와 동일 지표로 표기하지 않는다.
- 승인 파일의 `wall_time_limit_seconds`/`address_space_limit_bytes`로 더 작은 상한을
  명시할 수 있다. 상한 초과 시 전체 실행이 중단되고 남은 후보는 `NOT_RUN`이다.
- 예상 evaluator 호출 0; 실제 호출 카운터는 before/after 모두 104여야 한다.

## 6. 승인 artifact 필드 (Wave 9)

승인 파일은 다음 JSON 형태이며, 러너/CLI가 바이트 SHA-256을 `--approval-sha256`으로
별도 검증한다. 아래 값 중 `TBD`는 승인 전까지 채우지 않는다.

```json
{
  "contract": "r7-sf1a-execution-approval/1.0.0",
  "approval_id": "TBD-sf1a-1gpk-prep-approval-id",
  "status": "PENDING",
  "target_id": "1gpk",
  "preparation_policy": "PRESERVE_EXPLICIT_H",
  "candidate_ids": ["1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231"],
  "casf_file_sha256_by_candidate": {
    "1gpk_159": "4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad",
    "1gpk_182": "c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038",
    "1gpk_194": "7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72",
    "1gpk_231": "747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe"
  },
  "rev7_mapping_sha256_by_candidate": {
    "1gpk_159": "2f009ea8af34219c9432a2ee965617600e84b811f276c7b6b1ff93d2570dd0b4",
    "1gpk_182": "82edaf39883b51890b53bbd56277a23d1dc50b5b8309e72130ce2663bde0424f",
    "1gpk_194": "3163bc79687c292fbe78c81b216a458c9b220fe51b77131d827f6ba8c72a4967",
    "1gpk_231": "e626e7a6dd364b67f36471b072cf16600658fd3f074e2f1d86a275bf4edb402e"
  },
  "rev7_rows_sha256": "0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a",
  "frame_complex_sha256": "e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08",
  "frame_freeze_sha256": "a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30",
  "reference_mapping_sha256": "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645",
  "reference_mapping_artifact_sha256": "e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e",
  "candidate_set_sha256": "948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489",
  "selection_sha256": "cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd",
  "selection_file_sha256": "5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996",
  "evaluator_global_calls_before": 104,
  "evaluator_calls_allowed": 0,
  "approval_nonce": "TBD-single-use-nonce",
  "approval_message_id": "TBD-approval-message-id",
  "claim_path": "/secure/sf1a/claim.json",
  "issued_at": "TBD-ISO-8601-with-timezone",
  "expires_at": "TBD-ISO-8601-with-timezone",
  "loader_source_sha256": "5a6f7a3f1c3d2b872b00ebf897ef7af43ee6db1612b5f4b67db3611e36501808",
  "provider_source_sha256": "1e1f2b8c7b7db8508e4409a7b3d4f4f6fee8a14cdad1556abb7e8d103aadc9ac",
  "runner_source_sha256": "1ae64a9fad136575450b77589f009a2fd503367943bb0ee6efbed991cdc0e840",
  "policy_document_sha256": "c631a03cdc46f6f419f3e62ee8194a7eda3140fd25426d7451af74f1b0212119",
  "wall_time_limit_seconds": 300,
  "address_space_limit_bytes": 4294967296
}
```

필수 계약:

- `status`가 정확히 `APPROVED`가 아니면 로드 전에 `APPROVAL_NOT_APPROVED`.
- `approval_nonce`/`approval_message_id`는 비어 있지 않아야 하며 공백만 허용하지 않는다.
- `issued_at < expires_at`이고 현재 시각이 범위 안이어야 한다(timezone 없는 값 거부).
- `claim_path`는 CLI `--claim-path`와 정규화 절대경로가 같아야 하며, claim은 한 번만
  생성된다. 같은 승인/nonce 재사용은 출력 디렉터리가 달라도 `CLAIM_ALREADY_CONSUMED`.
- 네 source pin과 후보별 CASF/REV7 pin은 실제 파일/고정값과 일치해야 한다.
- 승인 파일 SHA-256은 `--approval-sha256`과 일치해야 한다(불일치 시 로드 전 거부).

## 7. 실행 CLI (Wave 9 감독 프로세스)

```bash
python3 tools/r7/run_sf1a_preparation.py \
  --approval <approval.json> --approval-sha256 <approval-file-sha256> \
  --claim-path <approval-bound-claim-path> --output-dir <empty-output-dir> \
  --candidate-input-dir <frozen-casf-input-dir> \
  --complex-pdb <1gpk_complex.pdb> --frame-freeze <frame-freeze.json> \
  --reference-mapping <sf1a-reference-mapping-artifact.json> \
  --wall-seconds 300.0 --json
```

- 부모 CLI는 감독 프로세스로 동작하고, 전체 300초는 OS timeout + 프로세스 그룹
  `SIGKILL`로 집행된다(자식은 예산을 초과해 생존할 수 없음).
- `RLIMIT_AS=4 GiB`는 감독 자식에서만 적용되고, 적용된 soft/hard limit과
  `address_space_limit_enforced`가 기록된다. `peak_rss_bytes` /
  `observed_memory_kind="peak_rss"`와 별도 지표다.
- 실제 bwrap 격리와 RDKit runtime identity 대조는 부모가 아니라 자식에서
  loader/provider 경로로 강제된다.
- exit code: 0 성공, 2 인자 오류, 3 승인/claim/preflight 거절, 4 의존성/실행/검증
  실패, 5 Agent A seam 누락, 6 300초 wall timeout, 7 child memory_exceeded,
  8 RLIMIT_AS 적용 불가(입력 로드 전 거절).
- 부분 실패/timeout/crash 시 partial ledger와 `supervisor_failure.json`을 보존하며
  자동 재시도·재생성은 없다.

자세한 내용은 `docs/r7/R7-SF-1A-PREPARATION-RUNNER.md`와
`docs/r7/R7-1GPK-CASF-LOADER-AND-PROVIDER.md`를 따른다.

## 8. 승인 요청

`SF-1A` 실행 승인 시 위 범위만 허용한다. SF-1B(common context 및 proposal 동결)와
SF-1C(실제 채점 4회)는 별도 승인이며, 이 초안 승인으로 자동 진행되지 않는다.
Wave 9는 승인서 초안·pin 번들·필드 감사까지만 완성하며 실제 승인은 발급하지 않는다.
SF-1A→SF-1B 필드 누락(docs/r7/R7-SF1A-SF1B-FIELD-AUDIT.md)은 Wave 9 당시의 과거 상태였다. Wave 10 artifact store/재진입 경로로 해소되었으며, 현재는 `r7-sf1a-artifact-store`(contract `r7-sf1a-molecule-artifact/1.0.0`) 경로가 그 연속성을 담당한다.

## 9. Wave 10 REV3 addendum — prepared-artifact handoff

- SF-1A 실행은 이제 `sf1a-run/` 전체 artifact를 남겨야 한다:
  `artifact_manifest.json`(complete=true), `receptor/{topology.json,coordinates.npy,record.json}`,
  `reference/{topology.json,coordinates.npy,record.json}`,
  `ligands/<candidate_id>/{topology.json,coordinates.npy,record.json}`.
  manifest가 incomplete거나 artifact SHA가 불일치하면 SF-1B 진입은 거절된다.
- SF-1A→SF-1B 필드 누락은 `r7-sf1a-artifact-store`(contract `r7-sf1a-molecule-artifact/1.0.0`)
  로 해소됐다. SF-1B는 원본 CASF를 다시 열지 않고 저장된 record/topology/float64 좌표에서
  `molecule`을 재구성한다.
- SF-1B 재진입 CLI:
  `python3 tools/r7/run_sf1b_prepared_reentry.py --run-dir <sf1a-run> --out <reentry.json> [--expected-target 1gpk] [--expected-candidates 1gpk_159,1gpk_182,1gpk_194,1gpk_231]`
  출력 계약 `r7-sf1b-reentry/1.0.0` (`status=PREPARED_CONTEXT_ONLY`,
  `scorer_called=false`, `evaluator_calls=0`), 기존 `--out` 덮어쓰기 금지, 실패 시 exit 2.
- 승인 pin은 `r7-evidence/r7-parallel-integration-w10/approval-pins.json`
  (계약 `r7-sf1a-approval-pins-w10/1.0.0`, 생성기 `tools/r7/freeze_sf1a_wave10_pins.py`)에
  갱신·기록됐다. 문서/소스 SHA는 이 pin을 기준으로 재동결한다.
- 실제 CASF 로드·분자 준비·SF-1B/SF-1C 실행은 여전히 별도 승인 전까지 HOLD다.
