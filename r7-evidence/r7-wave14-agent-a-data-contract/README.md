# Wave 14 Agent A — SF-1B → SF-1C 데이터 계약 감사

읽기 전용 감사. 실제 native scorer, 분자 계산, 채점, 도킹, CASF 재로드,
SF-1A 재준비, SF-1B 추가 실행은 하지 않았다. 기존 파일 수정 없음.

## 감사 대상

- 저장된 SF-1B 결과: `r7-evidence/r7-sf1b-1gpk-001/reentry.json`
- 저장된 SF-1A 준비 산출물: `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/`
- 제품 계약 소스:
  - `betelgeuze_engine_v2/docking/external_scoring_context.py`
  - `external_pose_adapter.py`, `external_real_scorer_inputs.py`,
    `external_real_scorer_worker.py`, `external_real_scorer_entry.py`,
    `external_scoring_runner.py`
  - `r7_sf1b_sf1c_product_bridge.py`
- 교차 확인용: Wave 13 통합 요약, Wave 12 보고서, Wave 13 브리지 테스트
- 현재 저장값과 정적 소스만 사용. Wave 12 결론을 그대로 채택하지 않음.

## 핵심 결론

1. 저장된 SF-1B reentry는 `PREPARED_CONTEXT_ONLY`,
   `scorer_called=false`, `evaluator_calls=0`, 후보 4개다.
   저장 파일에는 제품 `ExternalScoringContext`, `ExternalLigandTopology`,
   `ExternalReferenceBinding`, `ExternalPoseInput`, `DockingProposal`,
   `PreparedCandidateScoringInput`, `PreparedTargetScoringInputs` 또는
   제품 worker request body가 **하나도 없다**.
2. SF-1B `proposal_identities`는
   `r7-sf1b-candidate-proposal-binding/1.0.0`의
   candidate-proposal-binding digest이지
   `DockingProposal.proposal_fingerprint_sha256`이 아니다. 제품 제안
   fingerprint(`betelgeuze.engine_v2_docking_proposal/2.1.0`)는 저장값이
   0개이며 직접 동일시할 수 없다. provenance로만 연결해야 한다.
3. SF-1B `context.artifact_sha256`,
   `bound_set_digest_sha256`, `common_target_sha256`은 제품
   `ExternalScoringContext.fingerprint_sha256` 또는
   `TargetContextInputs.identity_sha256`과 payload/schema가 다르다.
   제품 digest 값은 저장되어 있지 않으므로 숫자로 대체할 수 없다.
4. 현재 브리지는 stored SF-1B reentry를 읽지 않는다.
   `build_product_bridge(loaded, ...)`가 로드된 SF-1A run에서 제품 객체를
   생성하며 SF-1B proposal identity는 provenance-only로만 다룬다.
   이는 소스/합성 테스트 기준이며 실제 영속 제품 객체는 아직 없다.
5. 게이트: 이전 11 BLOCKER / 4 GAP 중 보수적 "실제 저장 산출물로 실행
   증거까지 닫힘" 기준으로 5개 해소(blocker 2, gap 3), 10개 잔여
   (blocker 9, gap 1)다.

## 주요 필드 대응

전체 14행은 `audit-report.json`의 `field_mapping`에 있다.

| 제품 필드 | 저장 SF-1B/변환원 | 구분 | 주의 |
|---|---|---|---|
| `ExternalScoringContext.target_id` | `reentry.target_id` / `context.target_id` | DIRECT | `1gpk` |
| `ExternalScoringContext.receptor_system_sha256` | `context.receptor_identity_sha256` | DERIVED_EQUIVALENT | 같은 이름의 `context.receptor_system_sha256`을 복사하면 안 됨 |
| `receptor_atom_count` | SF1A receptor record | DERIVED | 브리지 로드 값 |
| `ligand_topology` | SF1A prepared record / 브리지 | MISSING_TRANSFORMED | elements/bonds/formal_charges 없음 |
| `ligand_partial_charges_sha256`, `charge_model` | 브리지 Gasteiger | MISSING_TRANSFORMED | 저장값은 formal-charge/1.0.0뿐 |
| `reference` | 브리지 `derive_product_reference_binding` | MISSING_TRANSFORMED | SF-1B reference_* digest는 제품 객체가 아님 |
| `pocket_definition_sha256` | `context.pocket_definition_sha256` | DIRECT | SF1A reference와 일치 |
| `scorer_id/version/config_sha256` | 없음 (caller authority) | MISSING_CALLER_INPUT | SF-1B에 scorer pin 없음 |
| `problem/search_space_fingerprint_sha256` | 제품 경로에서 계산 | MISSING_TRANSFORMED | SF-1B digest로 대체 금지 |
| `DockingProposal.proposal_fingerprint_sha256` | `proposal_identities` | NOT_EQUIVALENT_SCHEME | provenance only |
| `ExternalPoseInput`/`ExternalProposal` | SF1A candidate arrays | MISSING_TRANSFORMED | 제품 객체 저장 안 됨 |
| `Prepared*ScoringInput(s)` | 브리지 | MISSING_TRANSFORMED | 제품 입력 저장 안 됨 |
| product worker request | `reentry.worker_dry_run` | NOT_EQUIVALENT_RECEIPT_ONLY | receipt는 request body가 아님 |

### 확인된 실제 digest 관계

- `reentry.source_manifest_sha256` == SF1A `artifact_manifest.json` 파일
  SHA-256 ==
  `2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3`.
- SF-1B context의 `receptor_system_sha256`,
  `receptor_coordinates_sha256`, `pocket_definition_sha256`,
  `reference_coordinates_sha256`는 SF1A `receptor_reference.json`의
  `receptor_system_sha256`, `prepared_coordinate_sha256`,
  `pocket_definition_sha256`, `reference_coordinate_sha256`와 모두 일치.
- `artifact_digests`의 4개 digest도 SF1A `receptor_reference.json`과 모두
  일치 (`reference_mapping_sha256` 포함).
- `context.receptor_system_sha256`(fea26e...)와
  `context.receptor_identity_sha256`(bf3814...)는 서로 다르다. 후자는
  `canonical_system_sha256(receptor_system)`이며 제품
  `receptor_system_sha256`과 같은 유도식이다. 제품 값은 아직
  materialize되지 않았다.
- 후보 4개는 topology digest(`851b...`)와 formal-charge digest(`94e8...`)를
  공유하고 prepared coordinate digest는 4개로 서로 다르다. SF-1B dry-run
  receipt는 후보 ID/request hash/byte 수만 저장한다.

## 이전 11 BLOCKER 분류

`status`는 감사 판정이며, "잔여"는 소스 구현이 있어도 실제 저장 산출물에
제품 객체/실행 증거가 없으므로 해소로 세지 않는다는 뜻이다.

| Blocker ID | 판정 | mechanism | evidence |
|---|---|---|---|
| `CTX-SCHEMA-001` | 잔여 | 브리지가 로드된 SF1A에서 `TargetContextInputs`/제품 context 생성 | 저장 context 14키, 제품 dataclass 대비 10키 누락, context 계약 문자열 불일치 |
| `PROPOSAL-IDENTITY-001` | 잔여 | 브리지가 SF-1B identity를 provenance-only로 두고 제품 fingerprint 재계산 | 저장 제품 proposal fingerprint 0개, payload 키 전부 부재, 계약/schema 불일치 |
| `CONTRACT-CONFLICT-001` | 해소(개발 브리지 한정) | 감사 수정 계약과 브리지 문서로 개발 범위 승인 | 수정 문서 존재; 다만 실행 승인은 `NOT_GRANTED` |
| `LIGAND-TOPOLOGY-001` | 잔여 | 브리지가 charged all-atom 시스템에서 `ExternalLigandTopology` 생성 | 저장 파일에 elements/bonds/formal_charges 객체 없음 |
| `LIGAND-CHARGE-001` | 잔여 | 브리지가 RDKit Gasteiger 부분전하와 `ChargeModelEvidence` 생성 | 저장값은 formal-charge/1.0.0뿐, 부분전하 없음, scientific limitation 유지 |
| `LIGAND-REFERENCE-001` | 잔여 | 브리지가 SF1A 레코드에서 제품 reference binding 유도 | SF-1B reference_* digest는 제품 `ExternalReferenceBinding`이 아님 |
| `CANDIDATE-POSE-001` | 잔여 | 브리지가 SF1A 좌표/원자순서를 pose/proposal로 변환 | 저장 제품 pose/proposal 객체 없음 |
| `CANDIDATE-INGESTION-001` | 잔여 | 브리지가 `prepare_candidate_scoring_inputs` 호출 | 저장 제품 prepared input 없음 |
| `SCORER-IDENTITY-001` | 잔여 | caller authority/scorer pin/config/backend receipt가 입력 | SF-1B에 scorer identity/config/backend/authority receipt 없음 |
| `WORKER-REQUEST-001` | 잔여 | 브리지가 `build_worker_payload`로 제품 worker request 생성 | SF-1B dry-run은 receipt만 저장, 제품 request body 없음 |
| `PRODUCT-WORKER-BUG-001` | 해소(정적) | worker가 `context.ligand_topology.system_sha256`와 canonical ligand digest 사용 | 현재 worker 소스 확인, Wave13 요약의 45개 worker 테스트는 교차 확인만 함 |

## 이전 4 GAP 분류

| Gap ID | 판정 | mechanism | evidence |
|---|---|---|---|
| `DOC-CONTRACT-001` | 해소 | 브리지 문서/수정 계약 존재 | amendment 문서와 SHA-256 확인 |
| `RECEPTOR-DIGEST-001` | 해소 | `receptor_identity_sha256`이 제품 `receptor_system_sha256`과 같은 canonical 유도식 | 실제 두 SF-1B 필드가 다름을 확인, product materialization은 잔여 |
| `CANDIDATE-SCOPE-001` | 해소 | 후보 전체 공통 topology/charge scope 브리지 검사 | 후보 4개, unique topology 1, unique charge 1, coordinate 4 |
| `PRODUCT-INTEGRATION-001` | 잔여 | 실제 저장 산출물에 제품 bridge 출력과 worker/scorer 증거 보존 필요 | Wave13은 synthetic bridge 테스트만, worker_calls=0, scorer_calls=0 |

## SF-1C 실행 요청서에 반드시 기록할 필드

`audit-report.json`의 `sf1c_request_required_fields`에 전체 구조가 있다.

- 후보: 4개 candidate ID, SF1A candidate array SHA-256, SF-1B proposal
  identity(provenance), **제품** `DockingProposal.proposal_fingerprint_sha256`,
  `ExternalPoseInput`, `PreparedCandidateScoringInput`.
- context/proposal: 제품 context 계약/schema, context
  `fingerprint_sha256`, `TargetContextInputs.identity_sha256`,
  후보별 제품 proposal fingerprint. SF-1B artifact/bound-set/common-target
  digest를 제품 값으로 대체하지 말 것.
- source/runtime pin: 브리지 소스 SHA-256과 계약, 수정 계약, reference
  binding scheme, charge model schema, runtime/Python/OS/RDKit 버전,
  thread/CPU pin, worker backend provenance.
- 입력 manifest hash: SF1A manifest 파일 SHA-256, SF-1B
  `source_manifest_sha256`, reentry 파일 SHA-256, SF1A result/reference/
  후보 파일 SHA-256.
- 보존 대상: SF-1B reentry, SF1A manifest/result/reference/candidate arrays,
  브리지 소스/수정 문서, 감사 report/README/FILE-SHA.
- 금지 행위: native scorer/분자 계산/채점/도킹/CASF 재로드/SF1A 재준비/
  SF-1B 재실행/SF-1C 미승인 실행, SF-1B digest의 제품 계약 대체.
- SF-1C 실제 실행은 별도 명시적 승인이 필요하며 이 감사는 승인이 아니다.

## 재현 명령과 결과

실행한 명령:

```text
python3 tools/r7/audit_sf1b_sf1c_data_contract.py \
  --output r7-evidence/r7-wave14-agent-a-data-contract/audit-report.json
python3 tools/r7/audit_sf1b_sf1c_data_contract.py | sha256sum   # 2회 반복
python3 -m pytest tests/unit/test_r7_sf1b_sf1c_data_contract.py -q
```

결과:

- audit 도구 실행 exit 0.
- stdout 2회 SHA-256과 `audit-report.json` SHA-256이 모두
  `50c8043bf8f7fb1a1274c5092e2f7e0d9da5d4d8dc529d724a33f41702209f9d`로
  동일 (재현 가능).
- 신규 단위 테스트: `10 passed in 1.69s`.
  테스트는 저장 파일과 현재 소스만 읽으며 분자 계산/scorer 실행 없음.
- `audit-report.json` 크기: 78,979 bytes.

## 한계

- SF-1B artifact/proposal-binding payload가 저장되지 않아 digest를 저장
  산출물만으로 재계산할 수 없다.
- 제품 context fingerprint/TargetContextInputs identity가 아직
  materialize되지 않아 digest 비교는 schema/유도식 수준이다.
- Gasteiger 부분전하는 이 감사에서 생성하지 않았다. 브리지의
  `scientifically_validated=false` 한계를 그대로 둔다.
- 실제 SF-1C worker/scorer/backend 호환성은 실행/검증하지 않았다.

## 산출물

- `README.md` (this file)
- `audit-report.json`
- `FILE-SHA.tsv` (`README.md`, `audit-report.json` SHA-256)
