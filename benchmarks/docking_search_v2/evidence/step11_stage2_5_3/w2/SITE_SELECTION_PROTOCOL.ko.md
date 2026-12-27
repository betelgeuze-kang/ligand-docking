# Stage 2.5.3 W2 P0 위치 선택·민감도·캐시 검증 사전등록 프로토콜

- 작성 시점: Stage 2.5.3 신규 위치/캐시 분석 수행 **이전** (본 문서와 `pre_registration.json`을 분석 코드 작성 전에 별도 로컬 커밋)
- 범위: 동결된 31개 대조군 쌍(old13 + new9 + fresh9)의 **탐색적** 위치 감사. 31쌍은 outcome을 이미 본 기존 쌍이므로 독립 검증이 아니며, 독립 검증에는 별도 미래 사전등록이 필요하다.
- 동결 원칙: 기존 31쌍 판정, 분모, 사전등록, 증적, 캐시는 일절 보존한다. 임계값 변경, 쌍 교체, outcome 기반 위치 선택 금지. 근거 부족은 `UNKNOWN`으로 둔다.

## 1. 입력과 후보 식별

1. 입력 CIF는 기존 대조군 캐시의 실제 좌표(`old/new9/fresh9` control CIF)를 읽고, 원본 파일 SHA-256을 기록한다.
2. 리간드 인스턴스는 residue 단위로 식별하며 다음 필드를 모두 보존한다.
   - `pdb_id`, `model_index`(0-based), `auth_asym_id`, `label_asym_id`, `ccd`, `auth_seq_id`, `ins_code`, `altloc_set`, `occupancy_min`, `occupancy_max`, `all_atom_count`, `heavy_atom_count`
3. 인벤토리에는 비수용매 비중합체 잔기 중 기존 기준(heavy>=6, carbon>=1)을 포함하고, 기존 기준 밖의 target-CCD 잔기도 기록한다. 모델이 여러 개면 전부 인벤토리에 남기고 좌표 평가는 첫 모델(model 0; 원 동결 파서와 동일)만 사용하며, 비기본 모델의 target-CCD 존재는 별도 경고로 공개한다.
4. 원자/altloc/점유율 규칙: 인벤토리에 모든 원자와 altloc·점유율을 기록한다. 신규 primary conformer 접촉/포켓 계산은 점유율 >0 원자만 사용하고, altloc가 있으면 heavy-atom occupancy 합이 가장 큰 conformer를 고르되 동률이면 정렬된 altloc 문자열이 사전순으로 작은 쪽(blank < A < B…)을 고른다. 전 원자 점유율 0인 인스턴스는 후보에서 제외하고 `UNKNOWN_ALL_ZERO_OCCUPANCY`로 표시한다. 기존 동결 지표와 신규 primary-conformer 지표를 모두 공개한다.
5. 접촉·포켓·판정 임계값은 동결 엔진 그대로다: 접촉 5.0 Å, 포켓 반경 3.0 Å, overlap SUPPORTED >=0.50 / PARTIAL >=0.20, 최소 CA 쌍 40, 최소 정렬 비율 0.50, 최대 CA RMSD 4.0 Å, 5 Å 내 CA 비율 0.60. 체인 정합은 기존 `map_chain_to_full` 자가 서열 정합(coverage>=0.50, non-X mismatch 없음)을 유지하고 모든 자가 정합 체인을 평가한다. 체인-리간드 접촉 순위는 `(-contact_count, -heavy_count, chain.auth, chain.label)`이며 동률 최상위 체인 쌍이 서로 다른 call을 내면 `UNKNOWN_CHAIN_PAIRING_AMBIGUOUS`로 표시한다.
6. 리간드 역할: 각 족의 등록 target CCD를 공식 primary로 유지한다. P_02의 1RX2 NAP(primary)와 FOL(role alternative)은 각각 별도 후보로 평가하되, FOL이 공식 NAP 판정을 대체하지 않는다. target CCD가 `NA`인 비상동 음성(N_01–N_06, N_08, N_09)은 `NO_TARGET_LIGAND_NA`로 두고 리간드 위치 선택을 하지 않는다.

## 2. 물리적 위치·중복 탐지

1. 동일 선형 중복: 같은 PDB/model에서 (auth chain, auth_seq_id, ins_code, CCD)가 같은 분할 residue/altloc 변이.
2. 공간 중복: 같은 CCD에서 한 인스턴스의 primary heavy atom 중 최소 80%가 다른 인스턴스의 heavy atom 반경 1.0 Å 이내에 있으면 같은 물리적 위치(대칭 복사 없음, deposited 좌표만). union-find로 전이적 그룹화.
3. 31쌍 전체에서 같은 PDB+잔기 인스턴스가 2개 이상 쌍에 쓰이면 `PAIR_REUSE_DUPLICATE`, 같은 PDB의 다른 체인에 공간 중복이 있으면 `CROSS_CHAIN_DUPLICATE`로 기록한다. 중복은 물리적 위치 열거에서만 합치고 인벤토리에서는 삭제하지 않는다.
4. `duplicate_position_report.json`에 PDB별·31쌍 전체의 중복 위치 그룹, 공유 관계, 선택 영향 여부를 기록한다.

## 3. 위치 선택·동률·모호성 규칙 (outcome-independent)

1. mmCIF `_struct_site` / `_struct_site_gen`만 구조 주석 근거로 파싱한다. 리간드 잔기의 auth/label chain, comp_id, seq_id, insertion code, alt_id 중 일치 가능한 모든 식별자를 대조해 일치하는 `site_id`와 주석 문자열을 센다. 외부 DB/네트워크 주석은 금지한다.
2. target CCD viable 물리적 위치가 0개 → `UNKNOWN_NO_TARGET_LIGAND_POSITION`; 1개 → `OK_UNIQUE_POSITION`으로 선택(단일 위치 반례 테스트 필수).
3. 2개 이상일 때:
   - 구조 주석이 정확히 1개 위치에만 있고 나머지는 0이면 그 위치를 `OK_ANNOTATED_UNIQUE`로 선택.
   - 주석이 0개이거나 2개 이상이면 접촉 수·기하·관찰 call로 winner를 고르지 않는다. 모든 위치 조합을 평가해 call이 모두 같으면 `OK_MULTI_POSITION_STABLE`, 하나라도 다르면 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`으로 두고 모든 위치별 결과를 출력한다.
4. P_02는 target/role 후보를 분리해 `ROLE_ALTERNATIVE` 민감도를 보고한다. N_15는 2BXM IMN 2001/2002를 모두 평가해 1HA2 SWF 3001과의 조합별 overlap/call을 독립 계산한다. 기존 동결 판정(공식)은 변경하지 않고 `decision_change`로만 표시한다.
5. 누락 좌표/파싱 실패/체인 self-map 실패/전 점유율 0은 각각 `UNKNOWN_*` 사유를 남기고 조용한 통과 금지. 구조 파일의 원자·리간드·체인 순서를 바꿔도 중복 그룹, 주석, 후보 call 집합, 선택 상태가 불변임을 테스트한다.
6. 위치별 민감도: viable target CCD 위치의 query×reference 전 조합 + 역할 대체 리간드 조합을 평가해 후보별 접촉 잔기·선택 사유·overlap·판정을 `position_candidate_calls.tsv`에 남긴다. 후보 중 어느 하나라도 동결 공식 call과 다르거나 overlap 등급이 달라지면 `decision_change=true`.
7. 31쌍 연결표 `control_link_table.tsv`는 31행으로 원본 pair/panel/expected/observed/gate_pass, 원본 커밋·파일·행 해시·사전등록 해시, 현재 site-rule 상태/call, 후보 수/call/overlap, decision_change를 기계 판독 가능하게 연결한다.

## 4. P1 캐시 검증·무효화 규칙

1. 기존 `stage252_alt_mapping_audit_v1` 캐시는 PDB 목록·스키마만 검사하므로 신규 분석에서 재사용하지 않는다. 기존 캐시/증적은 읽기 전용.
2. 신규 content-addressed 캐시 `stage253_alt_mapping_audit_content_addressed_v2`는 다음을 포함한다.
   - rules/version: schema, mapping_rules_version, old/followup 모듈 SHA-256, coverage=0.50, non-X mismatch 규칙, 접촉 5.0 Å, 기타 파라미터.
   - inputs: 정렬된 (pdb_id, reference_hash) 쌍 목록, 1,588개 PDB별 **실제 CIF 바이트 SHA-256**, reference_hash별 **reference 서열 SHA-256**, 예상 CIF 해시.
   - results_by_pdb: PDB별 strict/tolerant chain mapping 결과 집합.
   - digests: canonical JSON 기반 `cache_key`(규칙+입력), `input_digest`(입력만), `result_digest`(결과), parse_failures, complete, counts.
3. 로드 시 검증:
   - schema/필수 필드/complete=true/rules 버전 불일치 거부.
   - 현재 디스크 CIF 실제 해시 전수 재계산, reference 서열 해시 전수 재계산, 예상 해시 대조; 1개라도 다르면 거부.
   - cache_key/input_digest/result_digest 재계산 대조; 필수 (pdb,ref) 쌍 누락/추가, parse_failures 은폐, count 불일치 거부.
   - 거부 시 현재 입력으로 처음부터 재계산하고 임시 파일+fsync+os.replace로 원자적 저장. `complete=false`/부분 파일/잔여 temp 파일은 재사용하지 않고 재시작 시 복구.
   - 정상 캐시는 재계산 없이 검증·재사용하며 hit/miss/invalid 카운터를 남긴다.
4. 실제 1,588 PDB / 1,944 ref-alt 매핑을 전수 재계산해 동결 `alt_mapping_audit.json` 결과 집합과 비교하고, 7,233 alt 행에 대해 `verify_frozen_alt_rows` 재검증(불일치 0 기대; 불일치 시 정직하게 보고)한다.
5. 무효화·정상 재사용·다른 좌표/서열/규칙·변조·부분/중단 캐시 복구를 합성 단위 테스트로 검증한다.

## 5. 경로 회귀 규칙

1. 기존 Stage2.5.2 `build_manifest`의 외부 `--evidence-dir`에서 `path.relative_to(ROOT)` ValueError (약 2048/2136행)를 실제 재현해 traceback을 `path_regression_log.json`에 기록한다.
2. 신규 모듈은 `--work-dir`, `--evidence-dir`를 받고, 저장소 ROOT 하위일 때만 relative 경로, 외부일 때 안전한 절대 POSIX 경로 + `path_scope=absolute_external`로 manifest를 만든다. `relative_to` 무조건 호출 금지.
3. manifest는 모든 입출력 파일의 sha256/bytes/path를 포함하고 `verify_manifest_hashes`가 각 파일을 다시 읽어 해시·크기·존재를 전수 재검증한다(불일치 0).
4. 신규 분석을 내부 기본 evidence-dir와 저장소 외부 임시 evidence-dir에서 각각 실행해 둘 다 exit 0, 출력 파일명 집합 동일, manifest 전수 검증, 사전에 정의한 결정표 TSV 4종(`ligand_position_inventory.tsv`, `position_candidate_calls.tsv`, `ligand_position_decision_changes.tsv`, `control_link_table.tsv`)의 바이트 동일성을 확인한다. 기존 증적/캐시는 덮어쓰지 않는다.

## 6. 산출물과 보고 상태

- 산출물: `pre_registration.json`, 본 문서, `ligand_position_inventory.tsv`, `position_candidate_calls.tsv`, `ligand_position_decision_changes.tsv`, `duplicate_position_report.json`, `control_link_table.tsv`, `alt_mapping_cache_audit.json`, `cache_integrity_tests.json`, `path_regression_log.json`, `pocket_audit_summary.json`, `REPORT.ko.md`, `sha256_manifest.json`.
- 최종 보고는 기존 실패(P_02, P_03, N_10, N_15)와 분모를 보존하고, N_15의 독립 수치, 위치 모호성/sensitivity, 캐시 비교 불일치 여부, 외부 경로 재현/수정 결과, 테스트·ruff 결과, 커밋·명령·해시·미해결 사항을 포함해 `READY_FOR_CENTRAL_REVIEW` 또는 `BLOCKED`로 제출한다. 중앙 수용 여부는 별도다.
