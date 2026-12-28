# Stage 2.5.5 W2 P1-01 선택·평가 프로토콜 (사전등록)

- 패널 ID: `stage2_5_5_w2_independent_multiposition_v1`
- 브랜치: `codex/step11-s25-w2-pockets-followup`
- 작업 시작 HEAD: `efa60c2cb9629246a4b1e3166315144e0d83d77e` / 사전등록 직전 HEAD(P0-01 포함): `0d35be86ec07d0b33ed81b65d877130661ed29fe`
- 사전등록 상태: `FROZEN_BEFORE_EVALUATION`
- 패널: **17쌍 / 21개 고유 PDB**
- 그룹 구성: ambiguous_multi_position 2, annotation_selected_unique_site_positive 1, domain_matched_pocket_discordant_negative 3, multiposition_positive_annotation_selected 1, multiposition_positive_cross_ligand 2, multiposition_positive_site_matched 5, nonhomolog_negative 2, single_position_positive 1
- 모든 결과 평가(접촉·정렬·RMSD·포켓 중첩·판정)는 이 파일과 `pre_registration.json`의 로컬 커밋 이후에만 수행한다. 사전등록 전에는 후보 구조의 서열/부위 주석/구조 메타데이터만 점검했고, 선택한 14쌍에 대한 접촉·정렬·RMSD·포켓 중첩·판정 결과는 계산하지 않았다.

## 1. 선정 근거·제외 기준·순서

- 1. Start from the 54 public candidate CIFs already staged in the Stage 2.5.4 candidate pool; 17-pair Stage 2.5.4 panel structures were treated as prior and excluded.
- 2. Exclude any candidate PDB with exact full-chain sequence match to the 4,775 prior reference FASTA, prior alternative-result query/reference sequence hashes, old31 control CIF sequences, or prior17 panel sequences; record excluded IDs and sources (exploratory only, not in strict independent panel).
- 3. Cross-check PDB-ID overlap with old 31 controls, prior 17-pair panel, 97 boundary cases, 277/573 sets, prior alternative table/PDB inventory and all prior local CIF inventories; require zero overlap for strict panel.
- 4. Enumerate target-CCD positions with frozen Stage 2.5.3 parser/duplicate/annotation logic for selection purposes only; no contact/alignment/RMSD/overlap outcome was computed before freeze.
- 5. Choose 17 pairs / 21 unique non-HSA PDBs: 8 multi-position positive-support pairs (5 same-CCD site-matched, 1 annotation-selected with pending reference positions, 2 cross-ligand), 1 annotation-selected unique-site positive, 1 single-position positive, 2 ambiguity-abstention tests, 3 domain-matched pocket-discordant negatives, 2 nonhomolog negatives. Expected calls and success rules are recorded per pair in panel_roster; all physical site combos remain in the evaluation denominator.
- 6. Freeze this roster, exclusions, expected calls, success rules, denominators, and protocol; commit pre_registration.json and SELECTION_PROTOCOL.ko.md locally before any outcome computation.
- 이전 31쌍·기존 17쌍·97경계·277/573·이전 대체 결과/PDB 목록·이전 로컬 CIF 목록과 PDB ID 겹침: old31=[], prior17=[], 97=[], 277=[], 573=[], alt=[], prior_local_cif=[].
- 후보 풀: 기존 Stage 2.5.4 공개 후보 CIF 54개 중 기존 17쌍에 쓰인 20개를 제외한 미사용 후보 34개에서 시작. 4,775 참조 서열 또는 이전 대체 서열과 전체 체인 서열 완전 일치하는 후보 ['1AFK', '1AN5', '2BX8', '2BXB', '2BXI', '2BXN', '2BXO', '8RCP', '9EOS']는 엄격 독립 패널에서 제외하고 탐색용으로만 분류했다. 선택한 21개 PDB는 모두 완전 서열/PDB ID 기준 비겹침임을 `sequence_overlap_audit`, `independence_audit`에 기록했다.
- 미선택 clean 후보: ['1HK3', '2BXE', '2VUF', '9IK6'] (패널 quota/중복 계열 등으로 미선택, 결과 지표 미계산).
- 리간드(CCD) 재사용: 신규 패널 target CCD=['2GP', 'DIF', 'DIU', 'GSH', 'LMR', 'LZ6', 'MLI', 'NPS', 'PLM', 'SIN', 'T3', 'T44', 'U2G', 'UMP', 'UPA', 'VWW']; old31 겹침=[]; prior17 겹침=['2GP', 'DIF', 'GSH', 'NPS', 'T44', 'UMP']. 리간드 재사용은 독립성 위반으로 간주하지 않지만 숨기지 않고 명시한다.
- 문헌 재사용: prior17 PubMed ID 겹침=['8428915'], 제목 겹침=1; old31 PubMed ID 겹침=[], 제목 겹침=0. PDB/서열 독립성과 문헌/리간드 재사용을 분리해 보고한다.

## 2. 패널 명단과 기대 판정

| pair_id | group | query PDB(chain) | query CCD(positions) | ref PDB(chain) | ref CCD(positions) | expected_primary_call | success_rule | seq identity |
|---|---|---|---|---|---|---|---|---|
| M55_M01 | multiposition_positive_site_matched | 1KBN(A) | GSH(2) | 3CSI(A) | GSH(4) | SUPPORTED_DOMAIN_POCKET_OVERLAP | multiposition_positive_support | 205/209=0.9809 |
| M55_M02 | multiposition_positive_site_matched | 1ETB(1) | T44(2) | 1SN0(A) | T44(2) | SUPPORTED_DOMAIN_POCKET_OVERLAP | multiposition_positive_support | 66/118=0.5593 |
| M55_M03 | multiposition_positive_site_matched | 1ETB(1) | T44(2) | 1ICT(A) | T44(2) | SUPPORTED_DOMAIN_POCKET_OVERLAP | multiposition_positive_support | 115/116=0.9914 |
| M55_M04 | multiposition_positive_site_matched | 1BQ1(A) | UMP(2) | 1HVY(A) | UMP(4) | SUPPORTED_DOMAIN_POCKET_OVERLAP | multiposition_positive_support | 143/264=0.5417 |
| M55_M05 | multiposition_positive_site_matched | 6HN0(A) | DIF(6) | 8BSG(A) | DIF(2) | SUPPORTED_DOMAIN_POCKET_OVERLAP | multiposition_positive_support | 422/583=0.7238 |
| M55_M06 | multiposition_positive_annotation_selected | 4J2V(A) | DIU(4) | 5OSW(A) | DIU(6) | SUPPORTED_DOMAIN_POCKET_OVERLAP | multiposition_positive_support | 436/581=0.7504 |
| M55_M07 | multiposition_positive_cross_ligand | 10GS(A) | VWW(2) | 3CSI(A) | LZ6(4) | SUPPORTED_DOMAIN_POCKET_OVERLAP | multiposition_positive_support | 206/208=0.9904 |
| M55_M08 | multiposition_positive_cross_ligand | 1SN5(A) | T3(2) | 1ETB(1) | T44(2) | SUPPORTED_DOMAIN_POCKET_OVERLAP | multiposition_positive_support | 66/118=0.5593 |
| M55_U01 | annotation_selected_unique_site_positive | 4LUF(A) | SIN(3) | 4LUH(A) | SIN(3) | SUPPORTED_DOMAIN_POCKET_OVERLAP | exact_expected_call | 583/583=1.0000 |
| M55_S01 | single_position_positive | 32LY(A) | NPS(1) | 32MA(A) | NPS(1) | SUPPORTED_DOMAIN_POCKET_OVERLAP | exact_expected_call | 511/578=0.8841 |
| M55_A01 | ambiguous_multi_position | 4LUF(A) | LMR(1) | 4LUH(A) | LMR(2) | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | exact_expected_call | 583/583=1.0000 |
| M55_A02 | ambiguous_multi_position | 4LUF(A) | MLI(2) | 4LUH(A) | MLI(2) | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | exact_expected_call | 583/583=1.0000 |
| M55_N01 | domain_matched_pocket_discordant_negative | 4LUF(A) | LMR(1) | 4LUH(A) | SIN(3) | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | exact_expected_call | 583/583=1.0000 |
| M55_N02 | domain_matched_pocket_discordant_negative | 32LY(A) | NPS(1) | 32MA(A) | PLM(1) | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | exact_expected_call | 511/578=0.8841 |
| M55_N03 | domain_matched_pocket_discordant_negative | 11BA(A) | UPA(2) | 11BG(A) | U2G(4) | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | exact_expected_call | 124/124=1.0000 |
| M55_N04 | nonhomolog_negative | 2VCV(A) | GSH(16) | 1ETB(1) | T44(2) | NO_DOMAIN_HIT | exact_expected_call | 19/118=0.1610 |
| M55_N05 | nonhomolog_negative | 1CH0(A) | 2GP(2) | 32MA(A) | NPS(1) | NO_DOMAIN_HIT | exact_expected_call | 23/104=0.2212 |

### 기대값 근거

- `M55_M01`: Homologous glutathione S-transferase structures with multiple unannotated GSH positions; all physical sites must be evaluated and a supported shared pocket is expected if any positions correspond.
- `M55_M02`: Homologous transthyretin structures carrying multiple unannotated T44 positions; multi-position consensus rule permits a supported shared-site result or an explicit ambiguity abstention.
- `M55_M03`: Homologous transthyretin structures (human wild type) with multiple unannotated T44 positions; expected shared central-channel pocket with all positions retained.
- `M55_M04`: Homologous thymidylate synthase structures with multiple annotated UMP positions; expected conserved active-site pocket with all annotated positions evaluated and no post-hoc site selection.
- `M55_M05`: Homologous ovine/leporine serum albumin structures with multiple unannotated DIF positions; expected shared drug-site pocket with ambiguity preserved when positions disagree.
- `M55_M06`: Homologous equine/caprine serum albumin with DIU; query has one structurally annotated position among four, reference has six unannotated positions, so the frozen annotation rule selects one query site while all reference positions are evaluated; expected supported pocket if any site matches.
- `M55_M07`: Homologous human glutathione S-transferase P1-1 structures with multiple unannotated inhibitor/ligand positions VWW (two) and LZ6 (four); expected shared active-site pocket, ambiguity preserved if positions disagree.
- `M55_M08`: Homologous sea bream/human transthyretin structures with multiple unannotated T3 (two) and T44 (two) positions in the central channel; expected shared pocket, ambiguity preserved if positions disagree.
- `M55_U01`: Homologous ovine serum albumin structures with same ligand SIN; each side has exactly one structurally annotated SIN site selected by the frozen annotation rule; expected corresponding supported pocket.
- `M55_S01`: Homologous avian serum albumin structures each with one unambiguous NPS position; expected supported shared pocket.
- `M55_A01`: Homologous ovine serum albumin with LMR at one annotated query position versus two unannotated reference LMR positions; the frozen annotation rule selects the query site and evaluates both reference sites; non-identical site-pair calls are expected to require abstention.
- `M55_A02`: Homologous ovine serum albumin with MLI at one annotated query position among two versus two unannotated reference positions; selected position combinations are expected to differ and require abstention under the frozen consensus rule.
- `M55_N01`: Homologous ovine serum albumin with LMR at its annotated BC1 position versus SIN at its annotated BC2 site; strong domain alignment expected but distinct ligand pockets expected to lack >=0.50 pocket overlap.
- `M55_N02`: Homologous avian serum albumin with NPS at its single site versus PLM at its single distinct fatty-acid site; strong domain support expected with discordant pockets.
- `M55_N03`: Identical-sequence bovine seminal ribonuclease structures with UPA (two annotated positions) versus U2G (four positions, three annotated) at a reported allosteric subsite; expected domain alignment with distinct active/allosteric pockets and no >=0.50 pocket overlap across selected combos.
- `M55_N04`: Unrelated protein families (glutathione S-transferase A3-3 versus transthyretin) with GSH and T44; expected global pairwise identity below 0.30 and no domain-qualifying hit.
- `M55_N05`: Unrelated protein families (RNase T1 versus avian serum albumin) with 2GP and NPS; expected global pairwise identity below 0.30 and no domain-qualifying hit.

## 3. 성공 조건·표본·분모

- **주요 분모**: 사전등록된 14쌍 전체. 그룹별 분모: ambiguous_multi_position 2, annotation_selected_unique_site_positive 1, domain_matched_pocket_discordant_negative 3, multiposition_positive_annotation_selected 1, multiposition_positive_cross_ligand 2, multiposition_positive_site_matched 5, nonhomolog_negative 2, single_position_positive 1.
- **다중위치 양성 성공 규칙**: 모든 물리적 표적 부위가 평가되고, 선택된 site-pair 판정 중 하나 이상이 `SUPPORTED_DOMAIN_POCKET_OVERLAP`이어야 하며, 선택 site-pair 판정이 서로 다르면 쌍 수준 consensus가 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`이어야 한다. 모든 선택 site-pair가 동일하면 전부 `SUPPORTED_DOMAIN_POCKET_OVERLAP`이어야 한다.
- **단일/주석선택/모호/음성 성공 규칙**: 사전 기대 판정과 관측 쌍 판정이 정확히 일치해야 통과한다. 모호 사례(M55_A01/M55_A02)는 기권(UNKNOWN_AMBIGUOUS_LIGAND_POSITION)이 기대 판정이며, 구분 가능한 positive/negative 사례와 함께 보고한다.
- **평가 분모**: 각 쌍의 모든 `(query physical site, reference physical site)` 조합을 평가·보고한다(14쌍 총 site-pair 조합 수: 134). UNKNOWN/실패도 누락하지 않고 분모에 포함한다.
- **표본 한계**: 54개 공개 후보 CIF에서 선별한 17쌍·21 PDB의 소규모 구조 감사 패널이며 확률적 일반화 표본이 아니다. 결과는 독립 외부 재현이나 중앙 수용을 주장하지 않는다.

## 4. 지표·규칙·UNKNOWN 처리

- 평가 엔진은 동결된 Stage 2.5.3 파서/사이트 로직과 Stage 2.5 엔진을 그대로 재사용한다. 접촉 5.0 Å, 포켓 반경 3.0 Å, 중첩 지원 ≥0.50 / 부분 ≥0.20, 도메인 정렬 잔기 ≥50, CA RMSD ≤4.0 Å, CA ≤5Å 비율 ≥0.60, 사이트 identity ≥0.30, MMseqs2 pinned binary·2 threads. 임계값 변경 없음.
- 사이트 선택: 고유 부위 1개면 그것; 복수 부위 중 구조 주석 정확히 1개면 모든 부위를 평가하되 주석 부위를 primary로 선택; 그 외 모든 부위 평가. 기하/결과 기반 타이브레이크 금지.
- 다중위치 consensus: 선택 site-pair 판정이 모두 같으면 그 판정, 다르면 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`. 체인 페어링/제한/누락/제로 점유/파싱 오류는 동결된 UNKNOWN 상태와 사유를 보존한다.
- 사후 변경 금지: 결과 열람 후 임계값·위치·분모·실패쌍 교체·성공 기준 변경 금지.

## 5. W3 열/키 계약

- 1차 쌍 키: `(panel_id, pair_id)`, 위치 키: `site_key`=`pdb|model|auth_asym|label_asym|ccd|seqid|ins|altloc`.
- 필수 열: `panel_id, pair_id, pair_position_id, query_site_key, reference_site_key, query_pdb, reference_pdb, position_status, position_primary_call, position_observed_call, position_reason, pair_observed_call, gate_pass, frozen_baseline_preserved`.
- 기존 31쌍/22행과 기존 17쌍/fresh9 증적은 재작성하지 않으며 원 해시와 27/31, 13/17 통과 및 P_02/P_03/N_10/N_15, S_03/A_01/A_02/N_03 실패를 보존한다.

## 6. 사전등록 해시

- `pre_registration.json` 생성 시점: 2026-12-28T00:51:41Z
- 이 문서와 JSON은 평가 코드 실행 및 결과 생성 이전에 로컬 커밋된다. 커밋 해시는 사후 증적 REPORT에 기록한다.
