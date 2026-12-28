# Stage 2.5.2 W2 대조군 테이블 규격 (W3 소비용)

## 1. 목적과 경계
- 이 문서는 `control_registry.tsv`, `control_panel_denominators.json`, `new_control_results.tsv`, `sha256_manifest.json`을 W3가 기계적으로 결합하기 위한 규격이다.
- Stage 2.5.2는 증적 전용이며 중앙 승인 산출물(중앙 수령 확인서 등)을 발급하지 않는다.
- 동결된 Protocol v2.2, 기존 임계값, 기존 대조군/사례 분모는 변경하지 않는다. 공식 K=101을 유지한다.

## 2. 파일과 조인 키
1. `control_registry.tsv`: 동결된 기존 13쌍(`panel_id=stage2_5_old13`)과 Stage 2.5.1 신규 9쌍(`panel_id=stage2_5_1_new9`)의 **22행** 마스터 테이블이다. 조인 키는 `(panel_id, pair_id)`이며 유일 식별자는 `control_uid = panel_id + '::' + pair_id`다.
2. `new_control_results.tsv`: Stage 2.5.2에서 결과를 보기 전에 독립적으로 사전등록한 **fresh 9쌍**(`panel_id=stage2_5_2_fresh9`)의 9행 결과다. 조인 키는 마찬가지로 `(panel_id, pair_id)`이며 `control_uid = stage2_5_2_fresh9::<pair_id>`다.
3. `control_panel_denominators.json`: 세 패널(old13 13쌍, Stage 2.5.1 new9 9쌍, fresh9 9쌍), 고정 분모 13/9/22/fresh9/31, 그룹별 pass/fail, 명시적 ID와 원본 파일 SHA-256을 담는다. 어떤 실패 쌍도 분모에서 제거하지 않는다.
4. `sha256_manifest.json`: 커밋된 모든 증적 파일과 동결 입력의 SHA-256/바이트 크기 목록. 자기 파일(`sha256_manifest.json`)은 명시적으로 제외한다.

### 동결 원본과 커밋·분모 연결

| 패널 | `panel_id` | 원본 커밋 | 기준 산출물 | 고정 분모 | 대조군 ID |
|---|---|---|---|---|---|
| Stage 2.5 기존 13쌍 | `stage2_5_old13` | `81cc49164` | `benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv` (원 사전등록 `.../step11_stage2_5/w2/pre_registration.json`) | 13쌍 / 24 PDB, 통과 11, 실패 2 (`P_02`, `P_03`) | `P_01`–`P_06`, `N_01`–`N_07` |
| Stage 2.5.1 신규 9쌍 | `stage2_5_1_new9` | `7d2fb5d5c` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv` (원 사전등록 `.../step11_stage2_5_1/w2/pre_registration.json`) | 9쌍 / 18 PDB, 통과 8, 실패 1 (`N_10`) | `P_07`–`P_11`, `N_08`–`N_11` |
| Stage 2.5.2 신규 9쌍 | `stage2_5_2_fresh9` | `c955b38a1` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv` (사전등록 `.../step11_stage2_5_2/w2/pre_registration.json`) | 9쌍 / 18 PDB, 통과 8, 실패 1 (`N_15`) | `P_12`–`P_15`, `N_12`–`N_16` |

`control_registry.tsv`의 각 행은 `source_commit`, `source_evidence_path`, `source_pre_registration_path`, `source_pre_registration_sha256`, `source_file_sha256`, `source_row_sha256`으로 원본과 연결된다. 후속 검증(Stage 2.5.1) 표는 `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/updated_case_results.tsv`, `updated_hit_calls.tsv`, `alternative_hit_results.tsv`, `updated_cluster_results.tsv`이며, 이번 Stage 2.5.2 결과는 `p1_case_transitions.tsv`, `p1_cause_audit.tsv`, `p1_cluster_impact.tsv`, `p1_sensitivity_summary.json`으로 별도 구분된다.

## 3. 컬럼 의미와 게이트 해석
- `expected_primary_call`은 사전등록 기대값, `observed_call`은 실제 호출, `expected_match`는 두 문자열의 정확 일치 여부다.
- `gate_pass`는 패널별 사전등록 게이트 결과다. 기존 13쌍/Stage 2.5.1 9쌍은 당시 동결된 게이트 의미를 보존한다. fresh9는 사전등록 성공조건을 따른다:
  - `positive_homolog`: `observed_call == SUPPORTED_DOMAIN_POCKET_OVERLAP`
  - `nonhomolog_negative`: `observed_call == NO_DOMAIN_HIT` (약한 도메인/포켓/비접촉 호출은 실패)
  - `domain_matched_pocket_discordant_negative`: `observed_call == DOMAIN_ALIGNED_NO_POCKET_OVERLAP`
  - `pair_success = expected_match AND group-specific gate`
- `gate_rule` 컬럼에 각 행의 판정 규칙을 명시했다. `fixes` 컬럼은 기존 실패의 P0 진단/고정 상태를 설명하는 감사 메모이며, 사후 점수 보정이나 기대값 변경이 아니다.
- `expected_match=0`이면서 `gate_pass=0`인 행은 실패로 그대로 보고한다. 임계값 변경, 대조군 교체, 사후 재선정은 금지된다.

## 4. W3 결합 규칙과 분모 보존
- 기존 22쌍 전체 분모: 13+9=22, 통과 19/22(실패 P_02, P_03, N_10은 동결 상태 그대로).
- Stage 2.5.2 fresh9는 별도 패널 분모 9쌍/18 PDB로 먼저 보고한다. 전체를 합산할 때만 `old13 + new9 + fresh9 = 31쌍`으로 명시하고, 어느 패널도 하위 선택하지 않는다.
- 사례/대체 구조 분모(97건, 431 hit, 2,179 alt PDB, 7,233 hit-alt, 3,529 reference-alt)는 Stage 2.5/2.5.1 동결 값과 동일하게 유지한다.
- strict 대표 판정은 `7 SUPPORTED / 10 INDETERMINATE / 47 UNRESOLVED / 33 EVALUATED_NO_SUPPORTED` 대각 전이를 유지한다. tolerant는 별도 민감도이며 대표 판정으로 절대 대입하지 않는다.

## 5. 해시 검증과 승인 금지
- 각 원본 행의 `source_row_sha256`은 TSV 원본 행을 정렬 JSON으로 직렬화한 SHA-256이고, `source_file_sha256`/`source_pre_registration_sha256`은 원본 파일 해시다.
- W3는 `sha256_manifest.json`으로 커밋 증적과 동결 입력을 검증한 뒤, `panel_id`/`pair_id`로 조인해야 한다.
- 이 산출물은 증적이며 중앙 승인/수용을 뜻하지 않는다.
