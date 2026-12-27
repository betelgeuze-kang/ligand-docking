# Stage 2.5.4 W2 P0-02 선택·평가 프로토콜 (사전등록)

- 패널 ID: `stage2_5_4_w2_independent_multiposition_v1`
- 브랜치: `codex/step11-s25-w2-pockets-followup`
- 시작 HEAD: `96429536e5e8872785c7482566414d287478a433`
- 사전등록 상태: `FROZEN_BEFORE_EVALUATION`
- 패널: **17쌍 / 20개 고유 PDB**
- 그룹 구성: ambiguous_multi_position 2, annotation_selected_unique_site_positive 1, domain_matched_pocket_discordant_negative 3, multi_position_positive_site_matched 6, nonhomolog_negative 2, single_position_positive 3
- 모든 결과 평가(접촉·정렬·RMSD·포켓 중첩·판정)는 이 파일과 `pre_registration.json`의 로컬 커밋 이후에만 수행한다. 후보 구조 목록/리간드 위치/구조 주석/서열 동일성 사전 점검 이외의 결과 지표는 사전등록 전에 계산하지 않았다.

## 1. 선정 근거·제외 기준·순서

- 1. Download/inspect public candidate structures in target families related to known control proteins (GST, RNase, TS, TTR, serum albumin) using local candidate CIF collection; no contact/alignment/overlap/RMSD evaluation was computed for candidate pairs before freeze.
- 2. Exclude any candidate PDB appearing in old 31 controls, 97 boundary cases, 277/573 sets, prior alt result table/CIF inventory, or prior reference FASTA (PDB-ID/sequence audit in independence_audit/sequence_overlap_audit).
- 3. Enumerate model0 non-void target-CCD sites using frozen Stage 2.5.3 parser/duplicate rules; record site keys, occupancy/altloc, annotations and primary heavy atom counts.
- 4. Choose 17 pairs (7 same-CCD multi-position positives including one annotation-selected positive, 3 single-position positives, 2 ambiguous-position pairs, 3 domain-aligned/pocket-discordant negatives, 2 nonhomolog negatives) using only structure identity/site annotations and target-CCD/group design, before any outcome computation.
- 5. Freeze this roster, expected calls, success rules, denominators, and evaluation protocol; commit this file alone before running the evaluator.
- 제외/금지 재사용: 기존 31쌍·97경계·277/573·이전 대체 결과/캐시와 PDB ID 겹침 없음. 관측 실패 사례 N_15, P_09, P_15, P_02는 신규 패널에 재사용하지 않음.
- PDB ID 겹침 감사: {"old31_pdb_overlap": [], "domain_review_97_pdb_overlap": [], "strict277_pdb_overlap": [], "all573_pdb_overlap": [], "prior_alt_pdb_overlap": [], "prior_local_cif_pdb_overlap": []}
- 서열/참조 겹침은 `pre_registration.json`의 `sequence_overlap_audit`와 `independence_audit`에 해시·건수로 기록. 리간드 IMN은 관측 N_15에 존재하나 신규 PDB(2BXQ/2BXK)를 쓰며 리간드 신규성은 주장하지 않고 중첩을 명시한다.

## 2. 패널 명단과 기대 판정

| pair_id | group | query PDB(chain) | query CCD(positions) | ref PDB(chain) | ref CCD(positions) | expected_primary_call | seq identity |
|---|---|---|---|---|---|---|---|
| P_01 | multi_position_positive_site_matched | 1AQW(A) | GSH(4) | 1GSY(A) | GSH(2) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 178/209=0.8517 |
| P_02 | multi_position_positive_site_matched | 1BIR(A) | 2GP(2) | 1I0X(A) | 2GP(5) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 103/104=0.9904 |
| P_03 | multi_position_positive_site_matched | 1AXW(A) | UMP(2) | 1KCE(A) | UMP(2) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 263/264=0.9962 |
| P_04 | multi_position_positive_site_matched | 1ETA(1) | T44(2) | 1F86(A) | T44(2) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 114/115=0.9913 |
| P_05 | multi_position_positive_site_matched | 1HK1(A) | T44(4) | 1HK2(A) | T44(4) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 552/553=0.9982 |
| P_06 | multi_position_positive_site_matched | 1AQW(A) | GSH(4) | 6Y1E(A) | GSH(4) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 209/209=1.0000 |
| P_07 | annotation_selected_unique_site_positive | 2BXQ(A) | IMN(2) | 2BXK(A) | IMN(1) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 582/582=1.0000 |
| S_01 | single_position_positive | 1HK4(A) | T44(1) | 1HK5(A) | T44(1) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 581/582=0.9983 |
| S_02 | single_position_positive | 4ZBR(A) | DIF(1) | 5DBY(A) | DIF(1) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 580/580=1.0000 |
| S_03 | single_position_positive | 2VDB(A) | NPS(1) | 5DBY(A) | NPS(1) | SUPPORTED_DOMAIN_POCKET_OVERLAP | 439/574=0.7648 |
| A_01 | ambiguous_multi_position | 1HK1(A) | T44(4) | 1HK4(A) | T44(1) | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | 553/553=1.0000 |
| A_02 | ambiguous_multi_position | 4Z69(A) | DIF(4) | 4ZBQ(A) | DIF(2) | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | 445/580=0.7672 |
| N_01 | domain_matched_pocket_discordant_negative | 4ZBR(A) | DIF(1) | 5DBY(A) | NPS(1) | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | 580/580=1.0000 |
| N_02 | domain_matched_pocket_discordant_negative | 1HK4(A) | T44(1) | 2VDB(A) | NPS(1) | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | 574/574=1.0000 |
| N_03 | domain_matched_pocket_discordant_negative | 1HK5(A) | T44(1) | 5DBY(A) | NPS(1) | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | 444/580=0.7655 |
| N_04 | nonhomolog_negative | 1I0X(A) | 2GP(5) | 1F86(A) | T44(2) | NO_DOMAIN_HIT | 18/104=0.1731 |
| N_05 | nonhomolog_negative | 1AQW(A) | GSH(4) | 1ETA(1) | T44(2) | NO_DOMAIN_HIT | 21/128=0.1641 |

## 3. 성공 조건·표본·분모

- **주요 분모**: 사전등록된 17쌍 전체. 그룹별 분모: 다중위치 양성 7, 단일위치 양성 3, 모호한 위치 2, 도메인 일치·포켓 불일치 음성 3, 비상동 음성 2. 전체 게이트는 17쌍 모두 해당 성공 규칙 통과 여부를 정직하게 보고한다.
- **다중위치 양성 성공 규칙**: 모든 물리적 표적 부위가 평가되고, 선택된 site-pair 판정 중 하나 이상이 `SUPPORTED_DOMAIN_POCKET_OVERLAP`이어야 하며, 선택 site-pair 판정이 서로 다르면 쌍 수준 consensus가 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`이어야 한다. 모든 선택 site-pair가 동일하면 전부 `SUPPORTED_DOMAIN_POCKET_OVERLAP`이어야 한다.
- **단일/모호/음성 성공 규칙**: 사전 기대 판정과 관측 쌍 판정이 정확히 일치해야 통과.
- **평가 분모**: 각 쌍의 모든 `(query physical site, reference physical site)` 조합을 평가·보고한다(17쌍 총 site-pair 조합 수: 96). UNKNOWN/실패도 누락하지 않고 분모에 포함한다.
- **표본 한계**: 54개 후보 CIF에서 선별한 소규모 17쌍으로 확률적 일반화 표본이 아니며, 대상 단백질 계열과 구조 선택이 통제된 구조 감사용 패널이다. 결과는 독립 외부 재현이나 중앙 수용을 주장하지 않는다.

## 4. 지표·규칙·UNKNOWN 처리

- 평가 엔진은 동결된 Stage 2.5.3 파서/사이트 로직과 Stage 2.5 엔진을 그대로 재사용한다. 접촉 5.0 Å, 포켓 반경 3.0 Å, 중첩 지원 ≥0.50 / 부분 ≥0.20, 도메인 정렬 잔기 ≥50, CA RMSD ≤4.0 Å, CA ≤5Å 비율 ≥0.60, 사이트 identity ≥0.30, MMseqs2 2 threads. 임계값 변경 없음.
- 사이트 선택: 고유 부위 1개면 그것; 복수 부위 중 구조 주석 정확히 1개면 모든 부위를 평가하되 주석 부위를 primary로 선택; 그 외 모든 부위 평가. 기하/결과 기반 타이브레이크 금지.
- 다중위치 consensus: 선택 site-pair 판정이 모두 같으면 그 판정, 다르면 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`. 체인 페어링/제한/누락/제로 점유/파싱 오류는 동결된 UNKNOWN 상태와 사유를 보존한다.
- 사후 변경 금지: 결과 열람 후 임계값·위치·분모·실패쌍 교체·성공 기준 변경 금지.

## 5. W3 열/키 계약

- 1차 쌍 키: `(panel_id, pair_id)`, 위치 키: `site_key`=`pdb|model|auth_asym|label_asym|ccd|seqid|ins|altloc`.
- 필수 열: `panel_id, pair_id, pair_position_id, query_site_key, reference_site_key, query_pdb, reference_pdb, position_status, position_primary_call, position_observed_call, position_reason, pair_observed_call, gate_pass, frozen_baseline_preserved`.
- 기존 31쌍/22행 및 fresh9 증적은 재작성하지 않으며 원 해시와 27/31 통과, P_02/P_03/N_10/N_15 실패를 보존한다.

## 6. 사전등록 해시

- `pre_registration.json` 생성 시점: 2026-12-27T23:30:05Z
- 이 문서와 JSON은 평가 코드 실행 및 결과 생성 이전에 로컬 커밋된다. 커밋 해시는 사후 증적 REPORT에 기록한다.
