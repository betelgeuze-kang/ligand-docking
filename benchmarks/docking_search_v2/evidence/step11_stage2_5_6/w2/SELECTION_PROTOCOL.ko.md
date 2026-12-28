# Stage 2.5.6 W2 · 독립 모호성 패널 선택 프로토콜 (결과 계산 전 사전등록)

- 패널 ID: `stage2_5_6_w2_independent_ambiguity_cross_target_v1`
- 사전등록 시각(UTC): `2026-12-28T03:45:43Z`
- 브랜치: `codex/step11-s25-w2-pockets-followup`
- 시작 HEAD: `b88c064406327c8b1d4f8b048be3d5b64ab664b9`
- 상태: `FROZEN_BEFORE_EVALUATION`
- 독립 검증: 기존 31/17/M55/97/573/4,775 참조 및 동결 Protocol v2.2와 분리된 신규 패널이며, 결과 계산 전에 로컬 커밋으로 동결한다.

## 1. 후보 풀과 선택 분모

- 동결 후보 풀(선택 전 공개 메타데이터 기준): **82 PDB**
- 선택 PDB: **16**, 제외: **66**
- 선택 구조쌍: **8**, 표적군: **8**, 표적 리간드 CCD: **16**
- 위치 조합: **88** (평가 분모에서 삭제하지 않음)
- 선택 단위: Primary candidate-selection unit is the PDB structure entry; primary evaluation unit is the pre-registered structural pair (8 pairs, no post-hoc replacements).
- 후보 원장 파일: `candidate_pool_ledger.tsv` (82행 전부, 선택/제외 이유 포함)
- 후보 메타데이터 캐시 SHA-256: GraphQL `a14b02f07015d4f0a60fb56017265c68b1449359a826d68fc12a8f69e4454b05`, REST `cd3585391cd76357a725fe76aabaecb2fc2f89c9ac58388ac2de188b3d2cda37`

### 후보 분류

- `excluded_not_selected_role_quota_or_evidence`: 37
- `excluded_prior_pdb_id_overlap`: 4
- `excluded_prior_sequence_overlap`: 6
- `excluded_prior_target_group_overlap`: 4
- `excluded_same_target_group_as_selected_pair`: 15
- `selected_panel`: 16
- 후보 풀 내 기존 로컬 CIF 겹침(탐색 제외, 선택 제외): `31XQ, 32CS, 7LML, 7LMW`
- 후보 풀 내 기존 alternative-hit PDB 겹침: `없음`

## 2. 독립성·재사용 교차감사

- 기존 31쌍 고유 PDB 60개, 기존 17쌍 고유 PDB 20개, M55 17쌍 고유 PDB 21개와 선택 PDB 겹침은 모두 0.
- 97/277/573 감사 목록, 기존 7,233행/2,179 PDB alternative-hit 목록, 기존 로컬 CIF 4935개(4746 PDB), 4,775개 prior reference FASTA와 선택 PDB/서열 겹침은 모두 0.
- 선택 패널의 16개 전 사슬 서열은 기존 참조·alternative-hit·old31/17/M55 서열과 완전 일치하지 않는다. 같은 구조쌍 내 query/reference의 완전 동일 서열(9OD1/9OJ7)은 표적 동일성 때문이며, 서로 다른 구조쌍 간에는 완전 동일 서열이 없다(독립 단위는 구조쌍과 표적군).
- 선택 표적군 10개 UniProt accession은 기존 274개 표적 UniProt과 겹침 0이며 서로 중복되지 않는다.
- 선택 표적 리간드 CCD 16개는 기존 old31/17/M55 표적 CCD 55개 및 alternative-hit 리간드 CCD 40개(합집합 94개)와 겹침 0이다.
- 후보 82개 PDB의 탄소 포함 비고분자 CCD 전체를 파싱해 기존 리간드 CCD와 대조했다. 기존 표적 CCD와 겹치는 후보는 23개, 기존 alternative-hit 리간드 CCD와 겹치는 후보는 1개이며, 선택 패널에서는 36EO의 MLI(기존 표적 CCD 집합)와 7M95의 CLR(기존 alternative-hit CCD 집합)이 비표적 공존 분자로 겹친다. 이들은 사전등록 표적 리간드(A1DNN, ZNC)와 무관하며, CCD별 겹침은 `candidate_pool_ledger.tsv`와 `ligand_overlap_audit`에 구분 기록했다.
- 선택 대표 문헌 키(PubMed/DOI/정규화 제목)는 기존 1,652개 문헌 키와 겹침 0이며 각 선택 항목의 1차 인용 근거를 보존한다.
- 기존 31/17/M55의 위치 조합·판정·기권·실패는 변경하지 않으며, 직전 M55 모호성 2건(4LUF–4LUH)은 독립 구조쌍 1개로만 계산한다.

## 3. 표적군 정의와 근거

표적군은 동결 CIF 메타데이터의 polymer entity UniProt accession과 서열·기능 설명으로 정의한다. 표적 리간드는 해당 등록 사슬의 binding pocket에 탄소를 포함한 비고분자 entity로서 좌표·접촉으로 확인된 CCD site를 사용한다. 구조쌍과 표적군을 모두 분리해 선택했고, 기존 표적군과 겹치거나 불확실한 후보는 선택하지 않았다.

- `M56_A01` (ambiguous_multi_position): `9OJE`(A1CCI, 2 sites)–`9OHA`(0FW, 1 sites); target=`UPPS_Q5F5X2` (Q5F5X2); expected=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`; rule=`exact_expected_call`
  - 기대 근거: Novel outer-membrane UPPS target group; holo structure contains two unannotated A1CCI physical sites versus one 0FW site in the reference, creating a genuine multi-position ambiguity probe independent of 4LUF-4LUH.
- `M56_A02` (ambiguous_multi_position): `33GZ`(A1KNR, 4 sites)–`33HA`(A1KNS, 4 sites); target=`DHX8_Q14562` (Q14562); expected=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`; rule=`exact_expected_call`
  - 기대 근거: Novel human DHX8 target group; four A1KNR physical sites (one per tetramer chain) versus four A1KNS sites without structural site annotations, created by distinct compounds 15 and 26 and tested as an independent multi-position ambiguity probe. Selected after 7LML/7LMW was excluded before unblinding because those PDB IDs occur in the broad frozen stage2_2/mmcif corpus.
- `M56_A03` (ambiguous_multi_position): `30TX`(9JK, 10 sites)–`30TY`(H3P, 5 sites); target=`PYCR1_P32322` (P32322); expected=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`; rule=`exact_expected_call`
  - 기대 근거: Novel PYCR1 target group; ten 9JK physical sites versus five H3P sites without structural annotations, a third independent structural pair and target group for multi-position ambiguity replication.
- `M56_P01` (multiposition_positive_site_matched): `30QJ`(A1J7D, 3 sites)–`30QL`(A1J7E, 3 sites); target=`QPCT_Q16769` (Q16769); expected=`SUPPORTED_DOMAIN_POCKET_OVERLAP`; rule=`multiposition_positive_support`
  - 기대 근거: Novel human QPCT target group; both structures have three unannotated ligand sites and related compounds occupying the same catalytic pocket, providing a distinguishable multi-position positive control.
- `M56_P02` (multiposition_positive_site_matched): `7M93`(YT1, 4 sites)–`7M95`(ZNC, 2 sites); target=`SIGMA2R_Q3MHW7` (Q3MHW7); expected=`SUPPORTED_DOMAIN_POCKET_OVERLAP`; rule=`multiposition_positive_support`
  - 기대 근거: Novel sigma-2 receptor target group; four YT1 sites versus two organic ZNC sites (both carbon-containing ligands, not a zinc ion), with both ligands occupying the orthosteric pocket.
- `M56_P03` (single_position_positive): `9OD1`(A1CAX, 1 sites)–`9OJ7`(A1CCN, 1 sites); target=`HIF2A_ARNT_Q99814_P27540` (Q99814,P27540); expected=`SUPPORTED_DOMAIN_POCKET_OVERLAP`; rule=`exact_expected_call`
  - 기대 근거: Novel HIF2A:ARNT target group; identical-chain PAS-B constructs with a single ligand site each and distinct HIF2A inhibitors occupying the same PAS-B pocket.
- `M56_N01` (domain_matched_pocket_discordant_negative): `36EO`(A1DNN, 1 sites)–`12FO`(GCP, 1 sites); target=`KRAS_P01116` (P01116); expected=`DOMAIN_ALIGNED_NO_POCKET_OVERLAP`; rule=`exact_expected_call`
  - 기대 근거: Novel KRAS G12V target group; the same protein domain is represented in both structures, but A1DNN is a switch-II pocket inhibitor whereas GCP is a guanine nucleotide in the nucleotide pocket.
- `M56_N02` (nonhomolog_negative): `7V3B`(PMB, 1 sites)–`21JK`(J9X, 1 sites); target=`LASSA_NP_DRAD_PYRALDOLASE_P13699_Q9RYM1` (P13699,Q9RYM1); expected=`NO_DOMAIN_HIT`; rule=`exact_expected_call`
  - 기대 근거: Novel non-homolog negative control; Lassa virus nucleoprotein exonuclease (P13699) and Deinococcus radiodurans pyruvate aldolase (Q9RYM1) are unrelated proteins from different target groups, each with a single ligand.

## 4. 사전등록 기대 라벨·성공/기권/중단 기준

- 3개 모호성 쌍(A01–A03)은 서로 다른 구조쌍·표적군에서 다중 위치 site를 전수 평가해, 선택 site 호출이 서로 다를 경우 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`을 보존한다. 사후에 특정 site를 고르지 않는다.
- 양성 대조군 P01–P03은 다중 위치(또는 단일 위치) 지지 규칙으로 `SUPPORTED_DOMAIN_POCKET_OVERLAP` 또는 사전등록된 지지 집합을 검증한다. N01은 도메인 정렬은 되나 포켓 비겹침(`DOMAIN_ALIGNED_NO_POCKET_OVERLAP`), N02는 비상동(`NO_DOMAIN_HIT`)을 검증한다.
- 성공 조건: 사전등록된 8쌍×위치 전수 행이 모두 존재하고 각 행의 `gate_pass`가 사전등록 `success_rule_id`와 일치하며 기대 라벨 일치율을 별도로 보고한다. 성공 여부와 무관하게 실패·UNKNOWN을 분모에 포함한다.
- 기권 조건: 좌표/서열 부족, 사슬 매핑 모호, 리간드 위치 미확정, 데이터 결측은 임의 대체 없이 `UNKNOWN_*` 또는 `UNRESOLVED_DATA`로 남기고 사유를 기록한다.
- 중단 기준: 사전등록 파일·동결 입력·이전 원장의 해시/커밋 계보 불일치, 선택 패널의 사전 기준 위반, 사전등록 커밋 이전 평가 흔적, 필수 행 누락 시 즉시 fail-closed로 중단한다. 결과를 본 뒤 임계값·분모·선택·기대 라벨을 바꾸지 않는다.

## 5. 고정 평가 규칙

- MMseqs2 binary: `/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs` (SHA-256 `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`, threads=2)
- MMseqs2 parameters: `--min-seq-id 0.25 -c 0.0 --cov-mode 0 -s 7.5 --max-seqs 20000 -e 10.0 --threads 2`
- 접촉 5.0 Å, pocket radius 3.0 Å, domain 최소 정렬 50, identity >=0.30, CA RMSD <=4.0 Å, within-5Å fraction >=0.60, aligned fraction >=0.50, pocket overlap supported >=0.50 / partial >=0.20.
- 성공 규칙: `exact_expected_call`은 `observed_primary_label == expected_primary_call`; `multiposition_positive_support`는 모든 위치 조합 존재 + 선택 호출 중 하나 이상 SUPPORTED + (모든 선택 호출 SUPPORTED 또는 상태가 UNKNOWN_AMBIGUOUS_LIGAND_POSITION)일 때 통과.

## 6. 동결 승인 금지와 보존

- 공식 K=101, G4·G6·R4.1 차단, 봉인·도킹·추론·재학습·승인 발행 없음.
- 이 사전등록 문서는 중앙 수용이나 실제 실험 승인을 의미하지 않는다.
- 사전등록 커밋 고정 문구: This pre-registration package is frozen in a separate local commit created before any evaluation; exact commit SHA, blob SHA-256 values and git ancestry are verified by module CLI and recorded in final evidence.
