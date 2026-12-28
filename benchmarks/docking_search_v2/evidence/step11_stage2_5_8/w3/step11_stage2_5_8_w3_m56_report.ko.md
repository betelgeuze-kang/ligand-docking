# Stage 2.5.8 · W3 · M56_A02/N01 기대 라벨 독립 재검토 보고서

## 0. 범위와 상태

- 단계/워커: **2.5.8 / W3**
- 상태: `AUDIT_COMPLETE_PROPOSALS_ONLY_PRODUCTION_APPROVAL_BLOCKED`
- 운영 승인 상태: `BLOCKED` (실제 승인 발행 없음)
- 기존 동결 증적·라벨·공식 K=101·G4/G6/R4.1 차단을 변경하지 않음.
- 결론은 중앙 검토용 **제안**이며 라벨을 확정/변경하거나 승인을 발행하지 않음.

### 0.1 단계 구분 (입력 / 검산 / 감사)

| 구분 | 역할 | 커밋 |
|---|---|---|
| 2.5.6 입력 패널 | 사전등록·제출된 M56 패널의 기대 라벨과 근거 | `4da9645015788d526658416db2e7c92f1bfa4626` (사전등록), `fa609dae888336e0934662c78157ac05c1221c32` (제출) |
| 2.5.7 검산 | W2/W3가 원자료로 규칙 통과·라벨 일치를 검산 | `8313b42173444d5d37fd662f85c8a3e2d6c8f4cd` (W2), `ef228e99869b8f3e38f45be3dd791952c10f48ed` (W3) |
| 2.5.8 감사 | 이 보고서: A02/N01 기대 라벨 근거를 독립 원좌표·주석·원문 초록으로 재검토 | 별도 W3 증적(본 디렉터리) · 제안만 제출 |

### 0.2 고정 커밋(전체 ID)과 계보 검증

| 역할 | 전체 커밋 ID | 부모 커밋 ID | 존재 |
|---|---|---|---|
| `input_panel_2_5_6_w2_preregistration` | `4da9645015788d526658416db2e7c92f1bfa4626` | `b88c064406327c8b1d4f8b048be3d5b64ab664b9` | True |
| `input_panel_2_5_6_w2_submission` | `fa609dae888336e0934662c78157ac05c1221c32` | `4da9645015788d526658416db2e7c92f1bfa4626` | True |
| `recomputation_2_5_7_w2` | `8313b42173444d5d37fd662f85c8a3e2d6c8f4cd` | `fa609dae888336e0934662c78157ac05c1221c32` | True |
| `recomputation_2_5_7_w3` | `ef228e99869b8f3e38f45be3dd791952c10f48ed` | `3fb440b00be186bf7fe8e6db7f6cd8e641b1cac2` | True |

- W2 사전등록→제출→2.5.7 검산 선형 계보: `{'w2_prereg_to_submission': True, 'w2_submission_to_recompute': True, 'w2_recompute_to_w3_recompute': False}`
- W3 2.5.7 검산 커밋은 W2 검산 커밋의 후손이 아님(독립 라인).
- 고정 증적 파일 16개 전부 SHA-256·바이트 재검증 완료.

### 0.3 원자료 검증

| PDB | 파일 | 바이트 | SHA-256 | 검증 |
|---|---|---|---|---|
| 33GZ | `33GZ.cif.gz` | 1052357 | `1051ad21d4fc4e1e1fedc37c95676cec75ac47e30ad5ea4298730d765be78f95` | True |
| 33HA | `33HA.cif.gz` | 1057166 | `2d798e6dee553de68120e43fd0bf8912fc8fb532f3d7fe201f5476e1f15d4da1` | True |
| 36EO | `36EO.cif.gz` | 113935 | `6584cb3f5636b9832479bddf1ec13c40c3646cc8ee059dba23b52589af451d80` | True |
| 12FO | `12FO.cif.gz` | 57494 | `ff6ec8fded1c239808bea555dfcd891ac876fdc3f45fc70d32564764b9363e43` | True |

### 0.4 증거 우선순위와 판정 보류 조건 (분석 전 고정)

1. **primary_public_literature_and_pdb_frozen_metadata_annotations** — 독립성: `public_publication_and_deposition_metadata_distinct_from_coordinates`; 용도: Original article bibliographic metadata (DOI/PMID/title/journal/year), PDB titles, release/resolution, _citation, _entity, _entity_poly, _pdbx_struct_assembly*, _struct_site, _struct_site_gen, _struct_conn and _chem_comp annotations; explicitly record source independence and disagreement. 한계: Only PubMed abstracts and metadata were accessible; full texts unavailable. Deposition annotations are author-provided and absence of annotation is not proof.
2. **frozen_raw_coordinates_independent_geometry_and_chemistry_recomputation** — 독립성: `primary_structural_measurement_from_pinned_cif_without_prior_code_or_output`; 용도: Raw CIF SHA-256/bytes; independently extracted ligand/chain/site mapping, crystallographic/NCS copy relationships, target-chain sequence alignment + CA Kabsch, 5.0 A contact and 3.0 A pocket residue sets, pocket overlap, ligand heavy-atom centroid and atom-proximity metrics. 한계: Coordinates are experimental models; the 5 A contact/3 A pocket rule is an operational geometric definition, not a standalone pharmacologic proof.
3. **frozen_2_5_6_preregistration_and_selection_protocol** — 독립성: `frozen_claim_context_not_experimental_truth`; 용도: Defines expected labels, selected site keys, success rules, panel denominator and analyst rationale under review; used only as the claim context to compare against independent evidence. 한계: Expected labels and rationale are the object of this audit and cannot justify themselves.
4. **frozen_2_5_6_and_2_5_7_computed_outputs** — 독립성: `prior_worker_computation_only_for_denominator_and_id_consistency`; 용도: After independent recomputation, verify total/denominator/ID consistency: 8 pairs, 88 positions, composite keys, 2.5.6/2.5.7 W2/W3 outcome agreement. 한계: Existing computed outputs are never used to justify expected labels; observed calls are cross-checked, not treated as primary evidence.

판정 보류 조건:
- Pinned commit lineage/file/raw CIF hash or byte count mismatch -> fail closed, stop audit, conclusion UNKNOWN.
- Any missing, duplicate, swapped or ambiguous ligand/chain/residue/coordinate mapping -> stop independent calculation and accept no expected label.
- Primary literature/PDB annotation conflicts with raw coordinate geometry in the conclusion direction -> do not arbitrarily prioritize either side; report UNKNOWN hold and record uncertainty.
- Even when expected-vs-observed mismatch is confirmed, never modify frozen expected labels, thresholds, panel, or rules; proposals only among RETAIN_EXPECTED_LABEL_BASIS / RECONSIDER_EXPECTED_LABEL / UNKNOWN.
- Separate label-basis insufficiency from rule error; if either remains unresolved -> RECONSIDER_EXPECTED_LABEL or UNKNOWN, never relax approval criteria.
- 현재 트리거된 조건: `[]`; 입력 완전성: `all_required_raw_and_frozen_materials_verified`.

## 1. 전체 패널 분모 보존 (8쌍 / 88위치)

- 2.5.6 입력·2.5.7 W2/W3 출력에서 쌍 8개, 위치 88개, 복합키 8/88개 보존 확인.
- 규칙 통과 6/8, 라벨 일치 4/8, 둘 다 통과 4/8.
- 실패 복합키: `stage2_5_6_w2_independent_ambiguity_cross_target_v1::M56_A02`, `stage2_5_6_w2_independent_ambiguity_cross_target_v1::M56_N01`
- A02 위치 16개, N01 위치 1개; 2.5.6/2.5.7 W2/W3 간 라벨·게이트 불일치 없음.
- 기존 2.5.6/2.5.7 증적은 이번 감사에서 수정하지 않음.

## 2. M56_A02 (33GZ / 33HA · DHX8 · 4×4 물리 위치)

- 사전등록 기대: `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`
- 사전등록 근거: Novel human DHX8 target group; four A1KNR physical sites (one per tetramer chain) versus four A1KNS sites without structural site annotations, created by distinct compounds 15 and 26 and tested as an independent multi-position ambiguity probe.
- 독립 재계산: 16/16 조합 평가, 호출 집합 `['SUPPORTED_DOMAIN_POCKET_OVERLAP']`, SUPPORTED 16/16, PARTIAL 0/16, NO_OVERLAP 0/16.
- 기하 범위: pocket_overlap 0.957219–0.994652, CA RMSD 0.202140–0.767032 Å, aligned shared contacts 22–23.
- 독립 observed: `SUPPORTED_DOMAIN_POCKET_OVERLAP`, status `OK_MULTI_POSITION_STABLE`, 다중위치 모호성 기준 충족: `False`.

### 2.1 구조·주석·복사본 대조

- **33GZ**: 제목 “'Crystal structure of human DHX8 in complex with compound 15 and ADP'”; resolution/experimental `2.2700`/`'X-RAY DIFFRACTION'` Å; `_struct_site` 0행 / `_struct_site_gen` 0행; assembly 4개 (author_defined_assembly, author_defined_assembly, author_defined_assembly, author_defined_assembly); polymer strand IDs `['A,B,C,D']`.
  - chem_comp A1KNR: synonym `None`, formula `'C21 H27 N O2'`; struct_conn covalent ligand-protein 0건.
  - chem_comp ADP: synonym `None`, formula `'C10 H15 N5 O10 P2'`; struct_conn covalent ligand-protein 0건.
- **33HA**: 제목 “'Crystal structure of human DHX8 in complex with compound 26 and ADP'”; resolution/experimental `2.2000`/`'X-RAY DIFFRACTION'` Å; `_struct_site` 0행 / `_struct_site_gen` 0행; assembly 4개 (author_defined_assembly, author_defined_assembly, author_defined_assembly, author_defined_assembly); polymer strand IDs `['A,B,C,D']`.
  - chem_comp A1KNS: synonym `None`, formula `'C20 H24 Cl N O2'`; struct_conn covalent ligand-protein 0건.
  - chem_comp ADP: synonym `None`, formula `'C10 H15 N5 O10 P2'`; struct_conn covalent ligand-protein 0건.
- **33GZ_internal**: 4 copies, all pairwise equivalent=`True`; CA superposition RMSD range 0.266383–0.767422 Å, ligand superposed RMSD range 0.153002–0.739031 Å, pocket overlap superposed 1.000–1.000, shared contacts 23–23, contact Jaccard 1.000–1.000, 3Å-residue Jaccard 0.667–1.000 (진단용; 경계 거리 민감).
- **33HA_internal**: 4 copies, all pairwise equivalent=`True`; CA superposition RMSD range 0.266110–0.697521 Å, ligand superposed RMSD range 0.074116–0.207841 Å, pocket overlap superposed 0.970–1.000, shared contacts 22–23, contact Jaccard 0.957–1.000, 3Å-residue Jaccard 0.667–1.000 (진단용; 경계 거리 민감).
- 위치 인스턴스 매핑: 4개 사이트, all_matched=`True`; 16/16 지지=`True`; 복사본 동등화 후 고유 결합위치 수=`1`; 다중위치 모호성 기준 충족=`False`.

### 2.2 원 논문·주석 대조
- 공개 초록(PMID 43146875, DOI 10.1021/acs.jmedchem.6c02973)은 DHX8 억제제 계열의 fragment-based discovery와 structure-guided optimization을 보고하나, compound 15/26나 다중위치 모호성 라벨을 언급하지 않음. PDB 제목은 33GZ=compound 15+ADP, 33HA=compound 26+ADP를 지지.
- 구조 주석: 두 구조 모두 `_struct_site` 행이 없고, 4개 author-defined monomeric assembly가 각각 하나의 DHX8 chain과 해당 ADP/화합물을 포함. 주석 부재 자체는 위치 모호성의 증거가 아님.

- **제안**: `M56_A02` → `RECONSIDER_EXPECTED_LABEL` (재검토 필요); 사유: All 16/16 site pairs independently classify as SUPPORTED_DOMAIN_POCKET_OVERLAP and all within-structure ligand copies are geometrically equivalent after protein-chain superposition; the pre-registered UNKNOWN_AMBIGUOUS_LIGAND_POSITION expected label is not justified by the allowed raw-coordinate evidence and conflicts with the frozen multi-position aggregation semantics. This is classified as expected-label basis insufficiency / label-expectation error, not a calculation-rule execution error: the frozen geometric thresholds and aggregation consistency checks execute without numerical disagreement.

## 3. M56_N01 (36EO / 12FO · KRAS · 선택 A1DNN vs GCP)

- 사전등록 기대: `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`
- 사전등록 근거: Novel KRAS G12V target group; the same protein domain is represented in both structures, but A1DNN is a switch-II pocket inhibitor whereas GCP is a guanine nucleotide in the nucleotide pocket.
- 독립 선택쌍 재계산: `PARTIAL_DOMAIN_POCKET_OVERLAP`; 기대 일치 `False`.
- 도메인 정렬: alnlen 168, identity 0.994048, CA RMSD 0.619730 Å, within-5Å 1.000, n_resolved 168.
- 주머니: query contacts 25, reference contacts 27, aligned shared contacts 6, pocket overlap **0.234234** (부분 기준 0.2 이상 → `PARTIAL_DOMAIN_POCKET_OVERLAP`).
- 기하 범위(4개 큐레이션 쌍): pocket_overlap 0.133005–0.917098, aligned ligand centroid distance 1.116165–17.903674 Å; 사전등록 선택 쌍 해소=`True`, 선택 리간드 인벤토리 완전성=`True`.
- 공통 접촉 잔기: ALA11, ALA59, LYS16, PRO34, THR58, VAL12

### 3.1 모든 탄소 함유 비고분자 리간드 및 역할별 대조

- **36EO** 비고분자 인벤토리(CCD/역할/탄소수):
  - `EDO` (36EO|0|A|B|EDO|201||blank): role=`crystallization_additive`, heavy=4, C=2, excluded=`crystallization_additive_excluded_from_drug_or_cofactor_pocket_comparison`
  - `EDO` (36EO|0|A|C|EDO|202||blank): role=`crystallization_additive`, heavy=4, C=2, excluded=`crystallization_additive_excluded_from_drug_or_cofactor_pocket_comparison`
  - `EDO` (36EO|0|A|D|EDO|203||blank): role=`crystallization_additive`, heavy=4, C=2, excluded=`crystallization_additive_excluded_from_drug_or_cofactor_pocket_comparison`
  - `EDO` (36EO|0|A|E|EDO|204||blank): role=`crystallization_additive`, heavy=4, C=2, excluded=`crystallization_additive_excluded_from_drug_or_cofactor_pocket_comparison`
  - `EDO` (36EO|0|A|F|EDO|205||blank): role=`crystallization_additive`, heavy=4, C=2, excluded=`crystallization_additive_excluded_from_drug_or_cofactor_pocket_comparison`
  - `EDO` (36EO|0|A|G|EDO|206||blank): role=`crystallization_additive`, heavy=4, C=2, excluded=`crystallization_additive_excluded_from_drug_or_cofactor_pocket_comparison`
  - `MLI` (36EO|0|A|H|MLI|207||blank): role=`crystallization_additive`, heavy=7, C=3, excluded=`crystallization_additive_excluded_from_drug_or_cofactor_pocket_comparison`
  - `GDP` (36EO|0|A|I|GDP|208||blank): role=`nucleotide_cofactor`, heavy=28, C=10, excluded=`None`
  - `MG` (36EO|0|A|J|MG|209||blank): role=`metal_ion_zero_carbon`, heavy=1, C=0, excluded=`zero_carbon_inorganic_or_metal`
  - `A1DNN` (36EO|0|A|K|A1DNN|210||blank): role=`drug_ligand`, heavy=48, C=32, excluded=`None`
- **12FO** 비고분자 인벤토리(CCD/역할/탄소수):
  - `MG` (12FO|0|A|B|MG|301||blank): role=`metal_ion_zero_carbon`, heavy=1, C=0, excluded=`zero_carbon_inorganic_or_metal`
  - `GCP` (12FO|0|A|C|GCP|302||blank): role=`nucleotide_cofactor`, heavy=32, C=11, excluded=`None`
  - `A1DI4` (12FO|0|A|D|A1DI4|303||blank): role=`drug_ligand`, heavy=46, C=31, excluded=`None`
  - `SO4` (12FO|0|A|E|SO4|304||blank): role=`inorganic_ion_zero_carbon`, heavy=5, C=0, excluded=`zero_carbon_inorganic_or_metal`
  - `SO4` (12FO|0|A|F|SO4|305||blank): role=`inorganic_ion_zero_carbon`, heavy=5, C=0, excluded=`zero_carbon_inorganic_or_metal`

| 쌍 | 선택 사전등록 쌍 | 기대 일치 | pocket_overlap | 3Å residue Jaccard | 공유 접촉 | 공통 3Å 잔기 | 분류 |
|---|---|---|---|---|---|---|---|
| A1DNN_vs_GCP | True | False | 0.234234 | 0.090909 | 6 | LYS16 | PARTIAL_DOMAIN_POCKET_OVERLAP |
| A1DNN_vs_A1DI4 | False | NOT_APPLICABLE_ALTERNATIVE_PAIR | 0.878378 | 0.500000 | 23 | ASP69,GLU62,HIS95 | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| GDP_vs_GCP | False | NOT_APPLICABLE_ALTERNATIVE_PAIR | 0.917098 | 0.666667 | 24 | ALA146,ALA18,ASP119,ASP30,LYS16,SER17 | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| GDP_vs_A1DI4 | False | NOT_APPLICABLE_ALTERNATIVE_PAIR | 0.133005 | 0.000000 | 3 | 없음 | DOMAIN_ALIGNED_NO_POCKET_OVERLAP |

### 3.2 원 논문·주석 대조
- GNE-6226 초록(PMID 43125370, DOI 10.1021/acs.jmedchem.6c02035)은 아미노피리딘 머리그룹이 KRAS switch-II 주머니의 보존 잔기와 상호작용한다고 보고(A1DNN=GNE-6226 매핑은 PDB 문맥 추론으로 명시).
- AMG 410 초록(PMID 43109609, DOI 10.1158/0008-5472.CAN-26-3067)은 가역적 pan-KRAS 억제제가 KRAS의 GDP(OFF)와 GTP(ON) 형태 모두에 결합한다고 보고하나 주머니 이름이나 3Å 겹침 수치는 제시하지 않음. 전문(full text)은 확보하지 못해 초록 밖 주장은 하지 않음.
- 구조 주석: 36EO는 A1DNN 외에 GDP를, 12FO는 GCP 외에 A1DI4(AMG 410)를 포함하며, 사전등록 선택 CCD는 두 약물/뉴클레오티드 후보 중 일부만 선택함. 대안 쌍들은 서로 다른 겹침을 보여 선택 쌍·라벨 범위가 결론에 중요함.
- 동반 리간드 근접성 `36EO_A1DNN_vs_GDP`: A1DNN vs GDP, 최소 중원자 거리 4.403 Å (≤3Å 0쌍, ≤5Å 1쌍), centroid 16.806 Å — co-bound ligands are close enough that shared-pocket attribution requires scope control.
- 동반 리간드 근접성 `12FO_GCP_vs_A1DI4`: GCP vs A1DI4, 최소 중원자 거리 4.809 Å (≤3Å 0쌍, ≤5Å 1쌍), centroid 16.851 Å — co-bound ligands are close enough that shared-pocket attribution requires scope control.

- **제안**: `M56_N01` → `RECONSIDER_EXPECTED_LABEL` (재검토 필요); 사유: The expected NO_POCKET_OVERLAP label is contradicted at the operational geometric definition: the selected A1DNN vs GCP pair has pocket overlap 0.234234 (>=0.2 partial threshold), 6 aligned shared contact residues (25 query vs 27 reference contacts), and domain RMSD/fraction support, so the frozen rule yields PARTIAL_DOMAIN_POCKET_OVERLAP. The literature/annotation basis for different pocket biology is plausible, but the pre-registered zero-overlap label is not justified by raw coordinates; this is an expected-label/operational-definition mismatch (or overly strong label wording).

## 4. 기대 라벨 근거 부족과 규칙 오류의 분리

- **A02 기대 라벨 근거 부족**: A02 expected UNKNOWN_AMBIGUOUS_LIGAND_POSITION is not supported by all-16/16 stable supported site geometry and contradicts geometric copy equivalence of the four crystallographic copies; frozen multi-position semantics does not establish distinct physical binding sites from equivalent copies.
- **N01 기대 라벨 근거 부족**: N01 expected DOMAIN_ALIGNED_NO_POCKET_OVERLAP is contradicted by raw-coordinate pocket overlap above the frozen partial threshold; co-bound ligand inventory and selection scope are explicitly documented.
- **A02 규칙/문구 오류 가능성**: No numerical/rule execution error identified: frozen rule yields a stable call when all 16 selected site pairs agree; expected UNKNOWN is a label-basis/interpretation problem requiring central review rather than label mutation.
- **N01 규칙/문구 오류 가능성**: No numerical/rule execution error identified: frozen operational rule yields PARTIAL at overlap>=0.2; expected zero-overlap wording/choice is an expected-label basis problem requiring central review rather than label mutation.
- **증거 부족 처리**: Any lack of literature full text or annotation is recorded as uncertainty; it is not silently converted into a label verdict.
- **기존 계산 출력 사용**: Used only for denominator/consistency checks and comparison; never to justify expected labels.

### 4.1 판정 보류 조건별 점검

- 조건 1 `pinned_commit_lineage_file_and_raw_cif_hash_or_byte_mismatch`: triggered=`False`; 상세: frozen_evidence_all_verified=True; raw_input_all_verified=True
- 조건 2 `missing_duplicate_swapped_or_ambiguous_mapping_or_incomplete_independent_calculation`: triggered=`False`; 상세: a02_complete=True; n01_complete=True
- 조건 3 `primary_literature_or_pdb_annotation_conflicts_with_raw_coordinate_geometry`: triggered=`False`; 상세: No primary source in the pinned 2015-2026 literature audit makes a quantitative 3 A pocket-overlap or multi-position-stability statement contradicting raw coordinates; abstract-only wording limitations are recorded separately.
- 조건 4 `frozen_expected_labels_thresholds_panel_or_rules_would_be_modified`: triggered=`False`; 상세: This audit emits proposals only; frozen labels/rules/panel remain byte-unchanged (frozen_evidence_all_verified=True).
- 조건 5 `label_basis_insufficiency_vs_rule_error_unresolved`: triggered=`False`; 상세: Both cases separately record label-basis insufficiency and rule/definition consistency.
- 판정 보류 권고 여부: `False`; 트리거 조건 수: `0`.

## 5. 반례·누락·오매핑 fail-closed 점검

- `raw_cif_sha256_tamper`: fail_closed=`True`
- `missing_raw_cif_input`: fail_closed=`True`
- `swapped_or_wrong_site_key`: fail_closed=`True`
- `ligand_mapping_pdb_mismatch`: fail_closed=`True`
- `panel_denominator_missing_pair`: fail_closed=`True`
- `panel_duplicate_composite_pair`: fail_closed=`True`
- `struct_site_absence_recorded_not_treated_as_ambiguity_proof`: fail_closed=`True`
- 전체 fail-closed: `True`; 단위 테스트에서도 원자료 해시 변조, 누락 파일, 사이트 매핑 오류, 분모 행/복합키 변조를 별도 확인.

## 6. 한계와 불확실성

- 전문 미확보 3편: `True`; 초록만 사용.
- 미매핑 사이트: None: all expected A02 and N01 site keys mapped exactly.; 누락 자료: None: all four raw CIF files and all pinned frozen evidence blobs hashed/verified..
- 리간드명 매핑: 33GZ/33HA titles name compounds 15/26 and raw CIF chem_comp maps A1KNR/A1KNS; 36EO/12FO titles name GNE-6226/AMG 410 and raw CIF chem_comp maps A1DI4 synonym AMG 410; A1DNN->GNE-6226 is inferred from PDB entry context and is flagged as not stated in the abstract.
- 운영적 주머니 정의 한계: 5 A contact and 3 A pocket heavy-atom overlap definitions are frozen operational proxies; they do not by themselves prove pharmacologic pocket identity.
- 제안 요약: A02: RECONSIDER_EXPECTED_LABEL / 재검토 필요 (expected UNKNOWN vs observed SUPPORTED_DOMAIN_POCKET_OVERLAP; 16/16 supported=True; copies equivalent=True). / N01: RECONSIDER_EXPECTED_LABEL / 재검토 필요 (expected DOMAIN_ALIGNED_NO_POCKET_OVERLAP vs observed PARTIAL_DOMAIN_POCKET_OVERLAP with pocket_overlap=0.234234).
- 제안은 라벨을 변경하지 않으며, 규칙 오류와 라벨 근거 부족을 분리한 중앙 검토용 권고임.
- A02의 위치 모호성 여부는 관측 호출만이 아니라 복사본 동등성·사이트 인스턴스 매핑과 함께 판단해야 함.
- N01의 12FO/36EO에는 다른 동반 약물/뉴클레오티드가 존재하므로 선택 CCD 범위와 3Å 접촉·잔기 겹침을 함께 보고함.
- 공개 논문 초록만 확보되었고 전문·구조 주석·리간드 위치 라벨은 원 논문 저자의 주장과 PDB 메타데이터를 구분해 해석함.

## 7. 비봉인 가드와 산출물

- 보존 가드: `BLOCKED`, `BLOCKED`, vault_sealed=False, STAGE2_TRAINING_AUTHORIZED=False.
- 공식 K=101; 실제 승인 발행 없음.
- 감사 프로토콜: `benchmarks/docking_search_v2/evidence/step11_stage2_5_8/w3/AUDIT_PROTOCOL.ko.md`
- 세부 원장: 
  - `step11_stage2_5_8_w3_m56_audit.json` (전체 독립 계산·근거)
  - `step11_stage2_5_8_w3_m56_panel_denominator.tsv` (8쌍/88위치 분모)
  - `step11_stage2_5_8_w3_m56_ligand_geometry.tsv` (A02 16쌍 + N01 4쌍)
  - `step11_stage2_5_8_w3_m56_copy_equivalence.tsv` (A02 복사본 동등성)
  - `step11_stage2_5_8_w3_m56_manifest.json` (파일 SHA-256/바이트)

본 감사는 워커 완료 산출물이며 중앙 수용·실제 승인·라벨 변경을 의미하지 않는다.
