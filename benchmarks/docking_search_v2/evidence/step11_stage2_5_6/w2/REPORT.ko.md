# Stage 2.5.6 W2 · 독립 모호성·표적군 대조군 확대 결과 보고

## 1. 범위와 분리 원칙

- 패널 ID: `stage2_5_6_w2_independent_ambiguity_cross_target_v1`
- 사전등록 커밋: `4da9645015788d526658416db2e7c92f1bfa4626`
- 사전등록 JSON SHA-256: `f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0`
- 선택 프로토콜 SHA-256: `8a79c70ce845d87fe9b14ee8e7daa4d51a04ccaed8aa2d9be3e8876bf1bb198e`
- 후보 원장 SHA-256: `aa7f4ecc3aa9bb274ba782e87cc18fc2385b1ea49c1f89de6899db2352bc099c`
- 기존 Stage 2.5.5 W2(M55 17쌍/21 PDB), Stage 2.5.4 17쌍, 기존 31쌍, 97/277/573 및 4,775 참조 자료는 동결·보존했다. 신규 결과는 별도 panel_id와 별도 증적으로 분리했다.
- 공식 K=101, G4·G6·R4.1 차단을 유지했으며 봉인·도킹·모델 추론·재학습·중앙 승인 발행은 수행하지 않았다.

## 2. 사전등록과 독립성 교차감사

- 후보 풀 82개 PDB 중 16개를 선택하고 66개를 사유와 함께 제외했다. 사전등록 커밋 이전에는 결과 파일을 생성하지 않았다.
- 선택 구조쌍 8개, 표적군 8개, PDB 16개, 표적 리간드 CCD 16개, 위치 조합 88개 전부를 분모에 유지했다.
- 기존 old31(고유 PDB 60개), prior17(20개), M55(21개), 97/277/573, alternative-hit(2,179 PDB), 로컬 CIF 인벤토리(4746 PDB), 4,775 참조 서열과 선택 PDB/서열 겹침은 모두 0이다.
- 선택 표적 접근가능 UniProt 10개는 기존 표적 UniProt과 겹침 0이며, 선택 리간드 CCD 16개는 기존 대조군 표적 CCD와 겹침 0이다. 선택 문헌 키도 기존 1,652개 문헌 키와 겹침 0이다.

## 3. 패널 구성과 분모

|group|pairs|gate pass|gate denom|label match|label denom|structural pairs|target groups|
|---|---:|---:|---:|---:|---:|---:|---:|
|ambiguous_multi_position|3|2|3|2|3|3|3|
|multiposition_positive_site_matched|2|2|2|0|2|2|2|
|single_position_positive|1|1|1|1|1|1|1|
|domain_matched_pocket_discordant_negative|1|0|1|0|1|1|1|
|nonhomolog_negative|1|1|1|1|1|1|1|

- 전체 규칙 통과: **6/8** (0.750000)
- 전체 기대 라벨 일치: **4/8** (0.500000)
- 기권/UNKNOWN 쌍: **4** (M56_A01, M56_A03, M56_P01, M56_P02)
- 실패 쌍: **M56_A02, M56_N01**; 라벨 불일치 쌍: **M56_A02, M56_P01, M56_P02, M56_N01**

### 쌍별 결과

|pair|group|structural pair|target group|query|reference|ligands|sites Q×R|selected/total|expected|label|status|gate|
|---|---|---|---|---|---|---|---:|---:|---|---|---|---|
|M56_A01|ambiguous_multi_position|9OHA--9OJE|UPPS_Q5F5X2|9OJE|9OHA|A1CCI–0FW|2×1|2/2|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|True|
|M56_A02|ambiguous_multi_position|33GZ--33HA|DHX8_Q14562|33GZ|33HA|A1KNR–A1KNS|4×4|16/16|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|SUPPORTED_DOMAIN_POCKET_OVERLAP|OK_MULTI_POSITION_STABLE|False|
|M56_A03|ambiguous_multi_position|30TX--30TY|PYCR1_P32322|30TX|30TY|9JK–H3P|10×5|50/50|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|True|
|M56_P01|multiposition_positive_site_matched|30QJ--30QL|QPCT_Q16769|30QJ|30QL|A1J7D–A1J7E|3×3|9/9|SUPPORTED_DOMAIN_POCKET_OVERLAP|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|True|
|M56_P02|multiposition_positive_site_matched|7M93--7M95|SIGMA2R_Q3MHW7|7M93|7M95|YT1–ZNC|4×2|8/8|SUPPORTED_DOMAIN_POCKET_OVERLAP|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|UNKNOWN_AMBIGUOUS_LIGAND_POSITION|True|
|M56_P03|single_position_positive|9OD1--9OJ7|HIF2A_ARNT_Q99814_P27540|9OD1|9OJ7|A1CAX–A1CCN|1×1|1/1|SUPPORTED_DOMAIN_POCKET_OVERLAP|SUPPORTED_DOMAIN_POCKET_OVERLAP|OK_UNIQUE_POSITION|True|
|M56_N01|domain_matched_pocket_discordant_negative|12FO--36EO|KRAS_P01116|36EO|12FO|A1DNN–GCP|1×1|1/1|DOMAIN_ALIGNED_NO_POCKET_OVERLAP|PARTIAL_DOMAIN_POCKET_OVERLAP|OK_UNIQUE_POSITION|False|
|M56_N02|nonhomolog_negative|21JK--7V3B|LASSA_NP_DRAD_PYRALDOLASE_P13699_Q9RYM1|7V3B|21JK|PMB–J9X|1×1|1/1|NO_DOMAIN_HIT|NO_DOMAIN_HIT|OK_UNIQUE_POSITION|True|

## 4. 독립 모호성 대조군 분석

- 사전등록 모호성 쌍은 3개이며 서로 다른 구조쌍 **3**, 서로 다른 표적군 **3**을 사용한다. 따라서 단일 구조쌍 반복이 아니며 구조쌍·표적군 수준에서 독립 단위를 분리했다.
- 선택 위치 조합 호출이 서로 다른 상태로 남은 쌍은 4개(전체 8쌍 기준)이며, 모든 모호성/실패/기권은 `ambiguity_failure_analysis.json`과 `all_position_ledger.tsv`에 보존했다.
- 직전 M55 모호성 2건은 모두 4LUF–4LUH 동일 구조쌍의 서로 다른 리간드였고, 그 한계를 그대로 보존했다. 이번 3개 모호성 쌍은 이전 0/2를 대체하지 않으며 독립 구조쌍 3개의 별도 증적이다.
- 모호성 쌍의 선택 조합 수: 68; 각 쌍의 위치별 호출·이유·접촉·overlap·RMSD는 분석 JSON의 `combo_details`에 전부 기록했다.

### 모호성 쌍별 요지

- `M56_A01`: `UNKNOWN_AMBIGUOUS_LIGAND_POSITION` 기대 → `UNKNOWN_AMBIGUOUS_LIGAND_POSITION` (status=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`), selected=2/2, selected calls={'DOMAIN_ALIGNED_NO_POCKET_OVERLAP': 1, 'PARTIAL_DOMAIN_POCKET_OVERLAP': 1}, gate=PASS, label_match=True
- `M56_A02`: `UNKNOWN_AMBIGUOUS_LIGAND_POSITION` 기대 → `SUPPORTED_DOMAIN_POCKET_OVERLAP` (status=`OK_MULTI_POSITION_STABLE`), selected=16/16, selected calls={'SUPPORTED_DOMAIN_POCKET_OVERLAP': 16}, gate=FAIL, label_match=False
- `M56_A03`: `UNKNOWN_AMBIGUOUS_LIGAND_POSITION` 기대 → `UNKNOWN_AMBIGUOUS_LIGAND_POSITION` (status=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`), selected=50/50, selected calls={'DOMAIN_ALIGNED_NO_POCKET_OVERLAP': 20, 'PARTIAL_DOMAIN_POCKET_OVERLAP': 12, 'WEAK_DOMAIN_NO_POCKET_SUPPORT': 18}, gate=PASS, label_match=True

### 실패·기권 목록

- 실패 `M56_A02` (ambiguous_multi_position): expected=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, observed=`SUPPORTED_DOMAIN_POCKET_OVERLAP`, gate=False, label_match=False
- 실패 `M56_P01` (multiposition_positive_site_matched): expected=`SUPPORTED_DOMAIN_POCKET_OVERLAP`, observed=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, gate=True, label_match=False
- 실패 `M56_P02` (multiposition_positive_site_matched): expected=`SUPPORTED_DOMAIN_POCKET_OVERLAP`, observed=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, gate=True, label_match=False
- 실패 `M56_N01` (domain_matched_pocket_discordant_negative): expected=`DOMAIN_ALIGNED_NO_POCKET_OVERLAP`, observed=`PARTIAL_DOMAIN_POCKET_OVERLAP`, gate=False, label_match=False
- 기권 `M56_A01`: status=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, label=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, 사전등록 모호성 여부=True, gate=True
- 기권 `M56_A03`: status=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, label=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, 사전등록 모호성 여부=True, gate=True
- 기권 `M56_P01`: status=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, label=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, 사전등록 모호성 여부=False, gate=True
- 기권 `M56_P02`: status=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, label=`UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, 사전등록 모호성 여부=False, gate=True

## 5. 기존 기준 보존 확인

- old31: 31쌍 중 27 통과 / 4 실패; 실패 N_10, N_15, P_02, P_03 보존.
- prior17: 13/17 통과, exact-label 12/17; 실패 S_03, A_01, A_02, N_03 보존.
- M55: 15/17 통과, exact-label 13/17; 실패 M55_U01, M55_N03 보존; 모호성 M55_A01, M55_A02는 동일 구조쌍 1개.
- 기존 결과 행과 판정 규칙은 수정하지 않았고, 신규 패널은 별도 사전등록·별도 panel_id·별도 산출물로만 추가했다.

## 6. 해석 한계와 주장 경계

- 표본은 8개 수작업 대조군(모호성 3, 양성 3, 음성 2)이며 모집단 무작위 표본이 아니다. 모호성 3쌍은 단일 구조쌍 반복에서 확장했지만 여전히 작고 제한된 표적군 커버리지를 갖는다.
- 양성 3쌍과 음성 2쌍은 각각 다중 위치 지지 및 도메인 일치/비겹침과 비상동 음성을 분리 검증하지만, 클래스 조건부 오류율을 추정할 만큼 크지 않다.
- 모호성 쌍의 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`은 사전등록된 다중 미주석 물리 site와 동결 규칙에 따른 기대이며 외부 실험적 site 배정으로부터 유도한 정답이 아니다. 판정기 출력을 사용해 정답을 정하지 않았다.
- 리간드 CCD와 1차 문헌은 감사된 이전 코퍼스와 겹치지 않지만, 표적군·폴드·화학 공간 커버리지는 8개 표적군으로 제한된다. 이 결과는 중앙 승인이나 봉인 사용 허가가 아니다.

## 7. 산출물 및 재현

- `pair_results.tsv`, `position_results.tsv`, `all_position_ledger.tsv`(88개 전 위치 조합), `candidate_position_ledger.tsv`, `group_summary.tsv`, `pair_target_summary.tsv`
- `independence_audit.json/tsv`, `ambiguity_failure_analysis.json`, `panel_summary.json`, `w3_column_contract.json/md`, `sha256_manifest.json`
- 재현: `python3 benchmarks/docking_search_v2/step11_stage2_5_6_w2_independent_ambiguity_panel.py run-audit` 후 커밋 시 `verify-only` (모두 pinned SHA 및 사전등록 조상 조건 검사).
