# Stage 2.5.8 W2 · P0-3 위치 의존성·기권 감사 (사후 분석)

## 범위와 고정 기준

- 이 보고서는 2.5.7 중앙 검토 이후의 **사후 분석**이며 새 공식 기준이 아니다. 임계값 조정, 위치·조합 재선택, 공식 규칙 교체는 하지 않았다.
- 시작 기준 커밋 `8313b42173444d5d37fd662f85c8a3e2d6c8f4cd`, P0-1 커밋 `fc6ed4e803d3509b826521f8d11435445de57088`, 사전 분석기록 커밋 `24203bd6b7a525bc0b4f88464c09c1388ed30410`.
- 사전 분석기록 SHA-256: `p0_3_preanalysis_protocol.json` `9ca559c95bcd0d5177cf30117c2a8fc1a5f2b705583fa95a009589acb254ba36`; `p0_3_preanalysis_protocol.md` `1396c244e1661ea4110d22c1e11f18542cb9aef73bed9c8fc2d6e330f16de628`.
- 동결 입력: M56(Stage 2.5.6 W2) 8쌍/88선택 위치, M55(Stage 2.5.5 W2) 17쌍/104선택 위치(총 134행, 미선택 30행은 원장에 보존하고 위치 분모에서 제외).
- 합계 고정 분모: 25쌍, 기대 양성 13, 기대 비양성 12(기대 기권 5, 확정 음성 7), 선택 위치 192.

## 동결 결과 보존

|패널|쌍|선택 위치|게이트 통과|라벨 일치|동시 성공(게이트∧라벨)|
|---|---:|---:|---:|---:|---:|
|M56|8|88|6/8|4/8|4/8|
|M55|17|104|15/17|13/17|13/17|
|합계|25|192|21/25|17/25|17/25|

M56의 6/8 게이트, 4/8 라벨 일치, 4/8 동시 성공은 변경되지 않았다. 기대 라벨 8쌍(UNKNOWN 3, SUPPORTED 3, DOMAIN_ALIGNED 1, NO_DOMAIN_HIT 1)과 규칙별 6 exact / 2 multiposition_positive_support도 그대로 보존된다.

## 위치별 지지·불확실성 (선택 위치 분모)

|패널|선택 위치|SUP|PART|INDET/WEAK|ALIGN/NOHIT/NONCT|지지율|불확실률|
|---|---:|---:|---:|---:|---:|---:|---:|
|M56|88|26|14|26|22|0.295|0.455|
|M55|104|46|0|0|58|0.442|0.000|
|합계|192|72|14|26|80|0.375|0.208|

## P01·P02 위치별 원자료 연결과 의존성

각 초점 쌍은 MMseqs2 원본 정렬 행과 1:1 해시로 연결했고, 사전등록된 모든 q-site × r-site 조합이 선택되었다(재선택 없음). 아래 행렬은 원장의 실제 `position_primary_call`, CA RMSD, 포켓 중첩, 도메인 구조 지지 여부를 축약한 것이다.

### M56_P01: 30QJ → 30QL

- 고정 결과: selected 9, SUP 6/9, 비지지 3/9, gate=True, observed_label=UNKNOWN_AMBIGUOUS_LIGAND_POSITION, expected=SUPPORTED_DOMAIN_POCKET_OVERLAP.
- 원자료 정렬: fident=0.993, alnlen=327, q=1..325, t=1..327, evalue=1.007E-248, bits=673.0; aligned columns=327, gaps=2, identical=325, mismatch=0.
- 원자료 파일 SHA-256 검증: original.tsv `adf880746a2e9415466167c8fc6367561e97e80a9da6d51b72c8f68bd4cafc08`, extended.tsv `56a85cc3df394f799141f9bdd86647ee8e0f5b2170dd6115aea7a2a790a83d1c`; query/reference FASTA 해시도 모두 일치.
- 조합 의존성: naive q×r=9, 비재사용 1:1 상한=3, 쌍 독립 단위 상한=1; 지지 위치 비율=0.667; q-site 지지 집중도=0.333, r-site 지지 집중도=0.500.
- 민감도: q-site 하나 제거 시 라벨 전환 0건, r-site 하나 제거 시 전환 1건, 셀 하나 제거 시 전환 0건; 균일 라벨로 만들기 위해 삭제할 최소 셀=3, 전부 SUPPORTED로 만들기 위해 필요한 비지지 셀=3.

사이트 매핑: Q1=30QJ:A:A1J7D:406, Q2=30QJ:B:A1J7D:405, Q3=30QJ:C:A1J7D:405; R1=30QL:A:A1J7E:404, R2=30QL:B:A1J7E:405, R3=30QL:C:A1J7E:405

| | R1 (30QL:A:A1J7E:404) | R2 (30QL:B:A1J7E:405) | R3 (30QL:C:A1J7E:405) |
|---|---|---|---|
|Q1 (30QJ:A:A1J7D:406)|SUP (0.122Å, ov=0.980, dom=True) | SUP (0.122Å, ov=0.980, dom=True) | INDET (7.256Å, ov=0.987, dom=False) |
|Q2 (30QJ:B:A1J7D:405)|SUP (3.089Å, ov=0.980, dom=True) | SUP (3.088Å, ov=0.980, dom=True) | INDET (5.957Å, ov=0.980, dom=False) |
|Q3 (30QJ:C:A1J7D:405)|SUP (3.105Å, ov=0.980, dom=True) | SUP (3.104Å, ov=0.980, dom=True) | INDET (5.956Å, ov=0.987, dom=False) |

- 기권 조건: 모든 선택 조합의 포켓 중첩이 동결 임계값 (0.50) 이상이고, 도메인 구조 지지값이 SUPPORTED=['True'] vs 불확실=['False']로 갈린다. CA RMSD 범위는 SUPPORTED 0.122–3.105Å, 불확실 5.956–7.256Å이며 동결 임계값 4.0Å가 두 집단을 분리한다.
- 게이트·기권 분리: 선택 호출이 이질적이어서(서로 다른 호출 2종) 쌍 라벨은 UNKNOWN이 되었지만, 동결 multiposition_positive_support 규칙은 전체 물리 조합 평가, ≥1 SUPPORTED, UNKNOWN_AMBIGUOUS_LIGAND_POSITION 상태 분기를 통해 gate=True이다. 이것은 기존 규칙의 작동이며 새 기준이 아니다.

### M56_P02: 7M93 → 7M95

- 고정 결과: selected 8, SUP 3/8, 비지지 5/8, gate=True, observed_label=UNKNOWN_AMBIGUOUS_LIGAND_POSITION, expected=SUPPORTED_DOMAIN_POCKET_OVERLAP.
- 원자료 정렬: fident=1.0, alnlen=164, q=2..165, t=1..164, evalue=4.326E-127, bits=346.0; aligned columns=164, gaps=0, identical=164, mismatch=0.
- 원자료 파일 SHA-256 검증: original.tsv `db2e7afadb55920767c7d9f9952a1cb8fddc12e58b71ff276492c2db1914e2b7`, extended.tsv `3dd20b0452dbbff3e8fd91d2ac19996c02f8ce5c09689659fc481b3a7dac1403`; query/reference FASTA 해시도 모두 일치.
- 조합 의존성: naive q×r=8, 비재사용 1:1 상한=2, 쌍 독립 단위 상한=1; 지지 위치 비율=0.375; q-site 지지 집중도=0.333, r-site 지지 집중도=1.000.
- 민감도: q-site 하나 제거 시 라벨 전환 0건, r-site 하나 제거 시 전환 1건, 셀 하나 제거 시 전환 0건; 균일 라벨로 만들기 위해 삭제할 최소 셀=3, 전부 SUPPORTED로 만들기 위해 필요한 비지지 셀=5.

사이트 매핑: Q1=7M93:A:YT1:201, Q2=7M93:B:YT1:201, Q3=7M93:C:YT1:201, Q4=7M93:D:YT1:201; R1=7M95:A:ZNC:201, R2=7M95:B:ZNC:201

| | R1 (7M95:A:ZNC:201) | R2 (7M95:B:ZNC:201) |
|---|---|---|
|Q1 (7M93:A:YT1:201)|SUP (0.679Å, ov=0.808, dom=True) | INDET (6.172Å, ov=0.796, dom=False) |
|Q2 (7M93:B:YT1:201)|SUP (3.802Å, ov=0.751, dom=True) | INDET (5.660Å, ov=0.791, dom=False) |
|Q3 (7M93:C:YT1:201)|INDET (5.426Å, ov=0.780, dom=False) | INDET (8.694Å, ov=0.761, dom=False) |
|Q4 (7M93:D:YT1:201)|SUP (3.867Å, ov=0.785, dom=True) | INDET (7.271Å, ov=0.822, dom=False) |

- 기권 조건: 모든 선택 조합의 포켓 중첩이 동결 임계값 (0.50) 이상이고, 도메인 구조 지지값이 SUPPORTED=['True'] vs 불확실=['False']로 갈린다. CA RMSD 범위는 SUPPORTED 0.679–3.867Å, 불확실 5.426–8.694Å이며 동결 임계값 4.0Å가 두 집단을 분리한다.
- 게이트·기권 분리: 선택 호출이 이질적이어서(서로 다른 호출 2종) 쌍 라벨은 UNKNOWN이 되었지만, 동결 multiposition_positive_support 규칙은 전체 물리 조합 평가, ≥1 SUPPORTED, UNKNOWN_AMBIGUOUS_LIGAND_POSITION 상태 분기를 통해 gate=True이다. 이것은 기존 규칙의 작동이며 새 기준이 아니다.

## 기권 감사 (고정 분모)

|층|쌍|게이트 통과|라벨 일치|동시 성공|관측 기권|기대 기권 보존|기대 기권 누락|예상 밖 기권|게이트 통과·라벨 기권|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|m56|8|6|4|4|4|2/3|1|2|4|
|m55|17|15|13|13|5|2/2|0|3|4|
|combined|25|21|17|17|9|4/5|1|5|8|
|multiposition_positive_support|10|10|6|6|4|0/0|0|4|4|
|exact_expected_call|15|11|11|11|5|4/5|1|1|4|

- 기대 기권 누락: `M56_A02`; 예상 밖 기권: `M56_P01, M56_P02, M55_M05, M55_M06, M55_N03`; 게이트 통과·라벨 기권: `M56_A01, M56_A03, M56_P01, M56_P02, M55_A01, M55_A02, M55_M05, M55_M06`.
- UNKNOWN 라벨과 UNRESOLVED_DATA는 기권으로 그대로 보고하며 양성·음성으로 변환하지 않는다.

## 기존 대조군에서의 사후 정책 비교 (제안, 공식 기준 아님)

R0/R1은 동결 결과이고 R2~R5는 같은 동결 대조군에 대한 사후 민감도·오판 비용 진단일 뿐이다. 어떤 정책도 공식 기준으로 채택하지 않았다.

|정책|전체 25쌍 TP/FN/FP/TN|민감도|거짓양성률|기대 UNKNOWN FP|기대 확정음성 FP|관측 기권 FN|관측 확정음성 FN|
|---|---:|---:|---:|---:|---:|---:|---:|
|R0_frozen_gate_pass|12/1/9/3|0.923|0.750|4|5|0|1|
|R1_frozen_label_supported|8/5/1/11|0.615|0.083|1|0|4|1|
|R2_unanimous_selected_supported|8/5/1/11|0.615|0.083|1|0|4|1|
|R3_any_selected_supported|12/1/4/8|0.923|0.333|3|1|0|1|
|R4_strict_majority_selected_supported|9/4/1/11|0.692|0.083|1|0|3|1|
|R5_frozen_gate_and_label_supported|8/5/0/12|0.615|0.000|0|0|4|1|

### 패널별 참고 (동일 R0~R5)

|정책|M56 민감도/FPR|M55 민감도/FPR|기대 양성층 민감도|기대 비양성층 FPR|UNKNOWN층 FPR|확정음성층 FPR|
|---|---:|---:|---:|---:|---:|---:|
|R0_frozen_gate_pass|1.000/0.600|0.900/0.857|0.923|0.750|0.800|0.714|
|R1_frozen_label_supported|0.333/0.200|0.700/0.000|0.615|0.083|0.200|0.000|
|R2_unanimous_selected_supported|0.333/0.200|0.700/0.000|0.615|0.083|0.200|0.000|
|R3_any_selected_supported|1.000/0.200|0.900/0.429|0.923|0.333|0.600|0.143|
|R4_strict_majority_selected_supported|0.667/0.200|0.700/0.000|0.692|0.083|0.200|0.000|
|R5_frozen_gate_and_label_supported|0.333/0.000|0.700/0.000|0.615|0.000|0.000|0.000|

## 독립 검증 표본 조건 (제안만; 공식 채택 아님)

쌍 단위 관측은 서로 다른 구조쌍/표적군이어야 하며 사이트 조합은 독립 표본으로 세지 않는다. 제로 실패일 때의 양측 95% Clopper-Pearson 최소 N은 다음과 같이 계산·검산되었고, 이는 제안일 뿐 공식 기준이 아니다.

|목표|단측 95% 최소 N|양측 95% 최소 N|
|---|---:|---:|
|민감도 ≥0.90|29|36|
|민감도 ≥0.95|59|72|
|거짓양성률 ≤0.10|29|36|
|거짓양성률 ≤0.05|59|72|

- 양성·비양성·기대 모호성 층을 각각 사전에 정의하고, pooled 사이트 조합으로 표본 수를 채우지 않는다. 현재 동결 대조군은 25쌍으로 이 제안 최소치에 미달하므로 독립 검증 자료가 더 필요하다.

## 재현·검증 및 변조 반례

- 실행: `python3 benchmarks/docking_search_v2/step11_stage2_5_8_w2_p0_3_position_dependency_audit.py audit --require-git`
- 검증: `python3 benchmarks/docking_search_v2/step11_stage2_5_8_w2_p0_3_position_dependency_audit.py verify --require-git`
- 단위 테스트: `python3 -m pytest -q tests/unit/test_step11_stage2_5_8_w2_p0_3_position_dependency_audit.py`
- 정적 검사: `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_8_w2_p0_3_position_dependency_audit.py tests/unit/test_step11_stage2_5_8_w2_p0_3_position_dependency_audit.py`
- 변조 반례 7종 모두 AuditError로 거부됨: `delete_selected_position_row` (True), `duplicate_position_row` (True), `unclassified_position_call` (True), `tamper_observed_pair_label` (True), `flip_frozen_gate_pass` (True), `tamper_protocol_denominator` (True), `nonnumeric_threshold_field` (True)

## 한계와 경계

- 이는 새 독립 대조군이나 새 공식 기준이 아니라 **동일 동결 대조군에 대한 사후 분석**이다. 위치 조합 간 의존성 때문에 9개/8개 조합을 독립 반복으로 해석하면 안 된다.
- P01/P02 초점 쌍의 기권은 포켓 중첩 부족이 아니라 동결 도메인 CA RMSD/구조 지지 임계값 분기에서 발생한다. 이 설명은 새 임계값 제안이나 임계값 재조정이 아니다.
- 표본 수 제안은 제로 실패 가정의 이론적 Clopper-Pearson 계산이며, 독립 검증 표본이 확보되기 전까지는 제안에 머문다.
- 로컬 정렬 원자료 캐시가 없는 환경에서는 `verify`가 코어 재계산과 증적 해시를 검증하되, 원자료 파일 재독은 로컬 캐시가 있을 때만 수행한다(부재를 허위 검증으로 표기하지 않음).

