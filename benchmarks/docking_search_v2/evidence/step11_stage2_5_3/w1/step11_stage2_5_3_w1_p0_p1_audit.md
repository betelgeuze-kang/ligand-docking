# Stage 2.5.3 W1 — P0-03 · P1-02 감사 보고서

- **schema**: `betelgeuze.stage11_stage2_5_3_w1_p0_p1_audit/1.0.0`
- **branch / base**: `codex/step11-s25-w1-g4` / `71db2b8c1bec9a2f7f64f7605d07cacc2f1f6ec7` (run head `9e79ed0c569924983018fcbdc0e0cdcfeae404e5`)
- **generated_at_utc**: `2026-12-27T20:40:50Z`
- **audit_status**: `READY_FOR_CENTRAL_REVIEW`
- **G4 gate**: `BLOCKED` (frozen K=101 유지, claim_flags 모두 false)

## 1. P0-03 — BindingDB `|r|` 스테레오화학/InChIKey 긴장성 감사

### 1.1 원자료 행과 제공 InChIKey vs RDKit 2D/3D/CCD/PubChem

| BindingDB row | ligand label | 제공 SMILES | 제공 InChIKey (stereo layer) | RDKit 2D key | PDB 3D key | PubChem CID/key | 행 판정 |
|---|---|---|---|---|---|---|---|
| 410527 | 1d / (8) | `CCC(=N)NCCC[C@H](N)C(O)=O \|r\|` | `ZYIBCZWVLDODOL-UHFFFAOYSA-N` (`UHFFFAOYSA`) | `ZYIBCZWVLDODOL-LURJTMIESA-N` | `ZYIBCZWVLDODOL-LURJTMIESA-N` | 44593548 / `ZYIBCZWVLDODOL-LURJTMIESA-N` | **UNKNOWN** (연결성 일치, 제공 키 stereo-unspecified vs 구조 S) |
| 410529 | 2a / L-257 | `COCCNC(=N)NCCC[C@H](N)C(O)=O \|r\|` | `XMBSMMCPKFDGEO-UHFFFAOYSA-N` (`UHFFFAOYSA`) | `XMBSMMCPKFDGEO-ZETCQYMHSA-N` | `XMBSMMCPKFDGEO-ZETCQYMHSA-N` | 11413609 / `XMBSMMCPKFDGEO-ZETCQYMHSA-N` | **UNKNOWN** (연결성 일치, 제공 키 stereo-unspecified vs 구조 S) |

| row | DOI / PMID | target / UniProt / sequence sha256 | Ki (nM) | PDB (citation DOI/PMID) | comp | PubChem CID / SID | BindingDB monomer / entry DOI | raw line / row sha256 |
|---|---|---|---|---|---|---|---|---|
| 410527 | 10.3109/14756366.2011.573480 / 21740101 | N(G),N(G)-dimethylarginine dimethylaminohydrolase 1 / O94760 / `2c53eba58f34bb04d399fdc340dffd55300d6c0334af7b7286539dbd62bb7323` | 145000.0 | 3I4A (10.1021/bi9007098 / 19663506) | LN5 | 44593548 / 252826949 | 152699 / 10.7270/Q24B3064 | 410528 / `669b1ec63b22832e` |
| 410529 | 10.3109/14756366.2011.573480 / 21740101 | N(G),N(G)-dimethylarginine dimethylaminohydrolase 1 / O94760 / `2c53eba58f34bb04d399fdc340dffd55300d6c0334af7b7286539dbd62bb7323` | 13000.0 | 2JAJ (10.1038/nm1543 / 17273169) | D20 | 11413609 / 251911201 | 141899 / 10.7270/Q24B3064 | 410530 / `a46d15a535abdebd` |

핵심 수치: 두 행 모두 원본 SMILES에 `|r|`가 있고 제공 InChIKey는 stereochemistry layer가 `UHFFFAOYSA-N`(unspecified)이다. 반면 RDKit은 `|r|`를 파싱해도 이를 보존/무시하면서 `@`를 절대 입체로 읽어 S 입체키를 생성한다. CCD LN5/D20의 CACTVS descriptor와 PDB 3I4A/2JAJ의 각 ligand copy(label_asym C,D) heavy-atom 3D 좌표에서도 동일한 S 키가 재도출되며, PubChem CID 44593548/11413609의 InChIKey와도 일치한다.

| row | PDB | comp | ligand chains | heavy atoms/chain | CCD formula | CCD key | 3D stereo (CIP) | 3D key (all chains) |
|---|---|---|---|---|---|---|---|---|
| 410527 | 3I4A | LN5 | C,D | 13,13 | C8 H17 N3 O2 | `ZYIBCZWVLDODOL-LURJTMIESA-N` | [('S',)] | ['ZYIBCZWVLDODOL-LURJTMIESA-N', 'ZYIBCZWVLDODOL-LURJTMIESA-N'] |
| 410529 | 2JAJ | D20 | C,D | 16,16 | C9 H20 N4 O3 | `XMBSMMCPKFDGEO-ZETCQYMHSA-N` | [('S',)] | ['XMBSMMCPKFDGEO-ZETCQYMHSA-N', 'XMBSMMCPKFDGEO-ZETCQYMHSA-N'] |

### 1.2 대안 증거와 논문 접근 한계

- PMID 21740101 / DOI 10.3109/14756366.2011.573480; 초록에는 `N(ω)-(2-methoxyethyl)-l-arginine (2a, L-257)`만 명시되고 `1d` 명칭은 없다(초록 내 1d 언급: `False`).
- EuropePMC: isOpenAccess=N, inEPMC=N, inPMC=N, hasPDF=N, hasSuppl=N. Unpaywall: bronze OA, license=None. OpenAlex: publisher bronze PDF only, repository 없음. Crossref: license metadata 없음.
- Springer/Taylor & Francis 원문 PDF/보충자료 직접 요청은 HTTP 403 Cloudflare로 차단되어 이번 감사에서 전문/표를 읽지 못했다. 따라서 **1d 표기와 원 논문 화합물 명칭은 미확인 한계로 남긴다** (구조/DB 증거로 입체화학 S는 확인되지만 원문 화합물 번호를 읽었다고 주장하지 않는다).
- PubChem CID 44593548/11413609의 isomeric SMILES/InChIKey는 S 키와 일치한다. SID JSON은 PubChem PUG REST `PUGREST.BadRequest`로 실패했고, PubChem policies URL 캐시는 404 페이지였다.

| row | 제공 키 stereo 상태 | 논문 compound 표기/지지 | RDKit/파서/정규화 | PDB citation | 판정과 분리 사유 |
|---|---|---|---|---|---|
| 410527 | unspecified | 1d / (8) / NOT_IN_ABSTRACT_AND_FULLTEXT_BLOCKED (``) | RDKit 2022.09.5 / Chem.MolFromSmiles(raw_smiles) default sanitize=True; no explicit parser parameters; CXSMILES |r| retained in _CXSMILES_Data / pre=ZYIBCZWVLDODOL-LURJTMIESA-N post=ZYIBCZWVLDODOL-LURJTMIESA-N | 10.1021/bi9007098 / 19663506 | **UNKNOWN** — {'connectivity': 'MATCH', 'provided_key_vs_rdkit_3d_pubchem': 'FIELD_MISMATCH_UNSPECIFIED_VS_S', 'opposite_R_observed': False, 'primary_source_absolute_stereo_label': 'UNKNOWN_ACCESS_BLOCKED', 'experimental_vs_coordinate_stereochemistry': 'UNKNOWN'} |
| 410529 | unspecified | 2a / L-257 / ABSTRACT_PARTIAL (`N(ω)-(2-methoxyethyl)-l-arginine (2a, L-257)`) | RDKit 2022.09.5 / Chem.MolFromSmiles(raw_smiles) default sanitize=True; no explicit parser parameters; CXSMILES |r| retained in _CXSMILES_Data / pre=XMBSMMCPKFDGEO-ZETCQYMHSA-N post=XMBSMMCPKFDGEO-ZETCQYMHSA-N | 10.1038/nm1543 / 17273169 | **UNKNOWN** — {'connectivity': 'MATCH', 'provided_key_vs_rdkit_3d_pubchem': 'FIELD_MISMATCH_UNSPECIFIED_VS_S', 'opposite_R_observed': False, 'primary_source_absolute_stereo_label': 'UNKNOWN_ACCESS_BLOCKED', 'experimental_vs_coordinate_stereochemistry': 'UNKNOWN'} |

- 명시적 필드 불일치(별도 기록): 제공 InChIKey(stereo-unspecified) vs RDKit 2D S / CCD descriptor S / PDB 3D S / PubChem S. 반대 R 입체는 원자료·3D·PubChem 어디에도 관찰되지 않는다.
- 접근 불가로 채워지지 못한 필드(별도 기록): 원논문 full text/supplement에서 1d/2a 화합물 라벨과 절대입체의 실험적 대응은 확인하지 못했다. 따라서 MATCH(원논문까지 확인)로 올리지 않고 원논문 실험 라벨은 UNKNOWN으로 유지한다.

### 1.3 `|r|` 모집단 및 5개 비교축 반례 17건

- BindingDB direct CC-BY 행 `93088`개 중 `|r|` 포함 `13796`행(그중 제공 InChIKey unspecified `13014`행, stereo specified `782`행). `|r|` 없음+unspecified `75738`행, `|r|` 없음+stereo specified `3554`행.
- RDKit 키가 평가된 `|r|` 행 `13796`개: 제공 키와 mismatch `13796`, match `0`. `|r|`는 RDKit이 파싱 시 `_CXSMILES_Data`에 보존하되 입체키 계산에는 반영/차단하지 않는다.

| category | row | raw SMILES | provided key | RDKit key / stripped-r key | mechanism |
|---|---|---|---|---|---|
| r_group_provided_key_unspecified_but_stereo_smiles | 410527 | `CCC(=N)NCCC[C@H](N)C(O)=O \|r\|` | `ZYIBCZWVLDODOL-UHFFFAOYSA-N` | `` / `` | relative marker `\|r\|` coexists with supplied stereo SMILES but provided key is stereo-unspecified |
| r_group_provided_key_unspecified_but_stereo_smiles | 410529 | `COCCNC(=N)NCCC[C@H](N)C(O)=O \|r\|` | `XMBSMMCPKFDGEO-UHFFFAOYSA-N` | `` / `` | relative marker `\|r\|` coexists with supplied stereo SMILES but provided key is stereo-unspecified |
| r_group_provided_key_unspecified_but_stereo_smiles | 99 | `O[C@@H]1[C@@H](O)[C@@H](Cc2ccccc2)N(C[C@@H]2C[C@H]2c2ccccc2)C(=O)N(C[C@H]2C[C@@H]2c2ccccc2)[C@@H]1Cc1ccccc1 \|r\|` | `DXYJAAZPNMQYKU-UHFFFAOYSA-N` | `` / `` | relative marker `\|r\|` coexists with supplied stereo SMILES but provided key is stereo-unspecified |
| r_group_provided_key_unspecified_but_stereo_smiles | 169 | `OCc1ccc(CN2[C@H](Cc3ccccc3)[C@H](O)CN(Cc3ccccc3)N(Cc3ccc(CO)cc3)C2=O)cc1 \|r\|` | `ZGLNLADIKLQLDI-UHFFFAOYSA-N` | `` / `` | relative marker `\|r\|` coexists with supplied stereo SMILES but provided key is stereo-unspecified |
| r_group_without_r_rdkit_generates_stereo_key | 410527 | `CCC(=N)NCCC[C@H](N)C(O)=O \|r\|` | `ZYIBCZWVLDODOL-UHFFFAOYSA-N` | `ZYIBCZWVLDODOL-LURJTMIESA-N` / `ZYIBCZWVLDODOL-LURJTMIESA-N` | RDKit ignores `\|r\|`; same topology without `\|r\|` produces a stereospecific InChIKey layer while the provided key is unspecified |
| r_group_without_r_rdkit_generates_stereo_key | 410529 | `COCCNC(=N)NCCC[C@H](N)C(O)=O \|r\|` | `XMBSMMCPKFDGEO-UHFFFAOYSA-N` | `XMBSMMCPKFDGEO-ZETCQYMHSA-N` / `XMBSMMCPKFDGEO-ZETCQYMHSA-N` | RDKit ignores `\|r\|`; same topology without `\|r\|` produces a stereospecific InChIKey layer while the provided key is unspecified |
| r_group_without_r_rdkit_generates_stereo_key | 99 | `O[C@@H]1[C@@H](O)[C@@H](Cc2ccccc2)N(C[C@@H]2C[C@H]2c2ccccc2)C(=O)N(C[C@H]2C[C@@H]2c2ccccc2)[C@@H]1Cc1ccccc1 \|r\|` | `DXYJAAZPNMQYKU-UHFFFAOYSA-N` | `DXYJAAZPNMQYKU-ACYUNPMUSA-N` / `DXYJAAZPNMQYKU-ACYUNPMUSA-N` | RDKit ignores `\|r\|`; same topology without `\|r\|` produces a stereospecific InChIKey layer while the provided key is unspecified |
| r_group_without_r_rdkit_generates_stereo_key | 169 | `OCc1ccc(CN2[C@H](Cc3ccccc3)[C@H](O)CN(Cc3ccccc3)N(Cc3ccc(CO)cc3)C2=O)cc1 \|r\|` | `ZGLNLADIKLQLDI-UHFFFAOYSA-N` | `ZGLNLADIKLQLDI-CZNDPXEESA-N` / `ZGLNLADIKLQLDI-CZNDPXEESA-N` | RDKit ignores `\|r\|`; same topology without `\|r\|` produces a stereospecific InChIKey layer while the provided key is unspecified |
| no_r_control_provided_key_unspecified | 442 | `CC(C)C1(CCc2ccc(O)cc2)CC(=O)C(Sc2cc(C)c(N)cc2C(C)(C)C)C(=O)O1` | `HPYCGBSIYDCTOZ-UHFFFAOYSA-N` | `` / `` | control: no `\|r\|`, no stereo marker, provided key unspecified (consistent) |
| no_r_control_provided_key_unspecified | 443 | `CC(C)C1(CCc2ccc(O)cc2)CC(=O)C(Sc2cc(C)c(NS(C)(=O)=O)cc2C(C)(C)C)C(=O)O1` | `LKQLSTRUEQYVIV-UHFFFAOYSA-N` | `` / `` | control: no `\|r\|`, no stereo marker, provided key unspecified (consistent) |
| no_r_control_provided_key_unspecified | 444 | `CC(C)C1(CCc2ccc(O)cc2)CC(=O)C(Sc2cc(C)c(NS(=O)(=O)c3ccccc3)cc2C(C)(C)C)C(=O)O1` | `OPLZOZKKMATPRR-UHFFFAOYSA-N` | `` / `` | control: no `\|r\|`, no stereo marker, provided key unspecified (consistent) |
| no_r_control_provided_stereo_specified_matches_rdkit | 60697 | `OC[C@@H](Cc1ccccc1)NC(=O)N1CCCC[C@H]1C(=O)OCCCCc1ccccc1` | `YIXGYTVGAPWXES-RPWUZVMVSA-N` | `YIXGYTVGAPWXES-RPWUZVMVSA-N` / `` | control: no `\|r\|`, RDKit key equals provided stereo-specific key |
| no_r_control_provided_stereo_specified_matches_rdkit | 60698 | `OP(O)(=O)OC[C@@H](Cc1ccccc1)NC(=O)N1CCCC[C@H]1C(=O)OCCCCc1ccccc1` | `WOEWYIHKJKVSDB-RPWUZVMVSA-N` | `WOEWYIHKJKVSDB-RPWUZVMVSA-N` / `` | control: no `\|r\|`, RDKit key equals provided stereo-specific key |
| no_r_control_provided_stereo_specified_matches_rdkit | 60699 | `OS(=O)(=O)OC[C@@H](Cc1ccccc1)NC(=O)N1CCCC[C@H]1C(=O)OC(CCCc1ccccc1)CCCc1ccccc1` | `VTJHQOJTLYMMRY-VTIYRKAUSA-N` | `VTJHQOJTLYMMRY-VTIYRKAUSA-N` / `` | control: no `\|r\|`, RDKit key equals provided stereo-specific key |
| r_group_provided_key_vs_rdkit_key_mismatch | 410527 | `CCC(=N)NCCC[C@H](N)C(O)=O \|r\|` | `ZYIBCZWVLDODOL-UHFFFAOYSA-N` | `ZYIBCZWVLDODOL-LURJTMIESA-N` / `` | provided key differs from RDKit-generated key in stereo layer; supplied SMILES has `\|r\|` |
| r_group_provided_key_vs_rdkit_key_mismatch | 410529 | `COCCNC(=N)NCCC[C@H](N)C(O)=O \|r\|` | `XMBSMMCPKFDGEO-UHFFFAOYSA-N` | `XMBSMMCPKFDGEO-ZETCQYMHSA-N` / `` | provided key differs from RDKit-generated key in stereo layer; supplied SMILES has `\|r\|` |
| r_group_provided_key_vs_rdkit_key_mismatch | 99 | `O[C@@H]1[C@@H](O)[C@@H](Cc2ccccc2)N(C[C@@H]2C[C@H]2c2ccccc2)C(=O)N(C[C@H]2C[C@@H]2c2ccccc2)[C@@H]1Cc1ccccc1 \|r\|` | `DXYJAAZPNMQYKU-UHFFFAOYSA-N` | `DXYJAAZPNMQYKU-ACYUNPMUSA-N` / `` | provided key differs from RDKit-generated key in stereo layer; supplied SMILES has `\|r\|` |

#### 명시적 stereo/connectivity 반례 (행별 4범주: unspecified, relative `|r|`, synthetic opposite R, same-connectivity 3형태)

| category | row | connectivity block | 제공/관측 S 키 | synthetic opposite R 키 (CIP) | 판정 범위 |
|---|---|---|---|---|---|
| unspecified_stereo_key | 410527 | `ZYIBCZWVLDODOL` | `ZYIBCZWVLDODOL-LURJTMIESA-N` | `ZYIBCZWVLDODOL-ZCFIWIBFSA-N` (['R']) | provided BindingDB key has no stereo layer; it cannot confirm or refute S/R |
| relative_stereo_marker | 410527 | `ZYIBCZWVLDODOL` | `ZYIBCZWVLDODOL-LURJTMIESA-N` | `ZYIBCZWVLDODOL-ZCFIWIBFSA-N` (['R']) | raw CXSMILES \|r\| marks relative stereochemistry; absolute configuration needs external reference |
| opposite_stereo_epimer_synthetic | 410527 | `ZYIBCZWVLDODOL` | `ZYIBCZWVLDODOL-LURJTMIESA-N` | `ZYIBCZWVLDODOL-ZCFIWIBFSA-N` (['R']) | synthetic counterexample: inverting the alpha-carbon produces R with identical connectivity |
| same_connectivity_three_stereo_forms | 410527 | `ZYIBCZWVLDODOL` | `ZYIBCZWVLDODOL-LURJTMIESA-N` | `ZYIBCZWVLDODOL-ZCFIWIBFSA-N` (['R']) | unspecified, observed S and synthetic R share one connectivity block |
| unspecified_stereo_key | 410529 | `XMBSMMCPKFDGEO` | `XMBSMMCPKFDGEO-ZETCQYMHSA-N` | `XMBSMMCPKFDGEO-SSDOTTSWSA-N` (['R']) | provided BindingDB key has no stereo layer; it cannot confirm or refute S/R |
| relative_stereo_marker | 410529 | `XMBSMMCPKFDGEO` | `XMBSMMCPKFDGEO-ZETCQYMHSA-N` | `XMBSMMCPKFDGEO-SSDOTTSWSA-N` (['R']) | raw CXSMILES \|r\| marks relative stereochemistry; absolute configuration needs external reference |
| opposite_stereo_epimer_synthetic | 410529 | `XMBSMMCPKFDGEO` | `XMBSMMCPKFDGEO-ZETCQYMHSA-N` | `XMBSMMCPKFDGEO-SSDOTTSWSA-N` (['R']) | synthetic counterexample: inverting the alpha-carbon produces R with identical connectivity |
| same_connectivity_three_stereo_forms | 410529 | `XMBSMMCPKFDGEO` | `XMBSMMCPKFDGEO-ZETCQYMHSA-N` | `XMBSMMCPKFDGEO-SSDOTTSWSA-N` (['R']) | unspecified, observed S and synthetic R share one connectivity block |

- 위 반례의 반대 R 키와 same-connectivity 3형태는 **합성 계산 반례**이며, 원자료/CCD/PDB/PubChem에서 관찰된 주장이 아니다. 연결성(14자 block)만으로는 절대입체를 구분할 수 없다는 것을 기계 검증하기 위한 것이다.

### 1.4 P0 판정

- `p0_fail_closed_pass`: **True**; checks `90/90` 통과; failures `[]`.
- 판정: `DETECTED_PROVIDED_KEY_VS_RDKIT_AND_3D_AND_PUBCHEM_DIVERGENCE` — 두 행 모두 **UNKNOWN**(MATCH 아님, 반대 R 주장 CONFLICT 아님). 제공 InChIKey는 stereo-unspecified인데 RDKit 2D, CCD descriptor, PDB 3D, PubChem 모두 S(stereo-specified)를 지지한다. BindingDB 제공 키를 절대 입체 증거로 쓰면 안 되며, 원논문 full text/supplement 접근 불가로 실험 화합물 표기 대응은 미확인이다.
- 회귀 보존: `{'p0_two_rows_raw_checks_all_pass': True, 'new2_split_remains_dev': True, 'new2_exposure_zero_fail_closed': True, 'baseline_tier_a_eval_ki_2_kd_0_unchanged': True, 'new_formal_eval_increment_0': True, 'frozen_baseline_preserved_for_official_count': True, 'dedup_counts_unchanged': True}`.

## 2. P1-02 — G4 친화도 회수 전략·출처·부족분

### 2.1 기존 동결 기준선과 회수 실적

- 기존 baseline clean group 18개 중 Tier-A Strict 3개: Ki eval **2/200** (7VIF, 7EW2), Kd **0/200**; train Ki 1개(3B92). 고유 리간드 2개, 고유 표적 복합체 3개, DOI 2개(PMID 2개).
- 회수 재감사: BindingDB direct 93088행 → Tier-A 숫자 9999행 → RDKit invalid 32 / valid 9967 → RCSB entry 74597개 검색, target match 3365 → strict-3D synthetic record 581개 중 valid 553 / invalid 28, valid rows 548, valid PDB 540, valid IK 329. 552 endpoints → kept group 381 / conflict 14 → clean group 6 (baseline overlap 4 + 신규 2).
- 신규 2개: `G4GROUP:31649e...` BDB:410527 Ki 145,000 nM / PDB 3I4A / `ZYIBCZWVLDODOL-LURJTMIESA-N` / split **dev**, `G4GROUP:5cfd1e...` BDB:410529 Ki 13,000 nM / PDB 2JAJ / `XMBSMMCPKFDGEO-ZETCQYMHSA-N` / split **dev**. 따라서 공식 eval 증가분은 **0**이고, 두 행은 P0-03 제공 키 불일치 및 source-invariant/회귀 검사 때문에 승격하지 않는다. 노출 검사(new2 PDB training/eval/docking/scope/locked)는 모두 0으로 fail-closed 통과.

### 2.2 P1-02 보고 오류 재현·교정 — 활동 원장 vs 비교(hit) 원장

- **모집단 분리**: 전체 활동 406건 = strict-3D valid 37 + invalid 369; 비교(hit) 969건 = valid hit 37 + non-valid hit 932 (no_target 918 + element 10 + contacting_chain 4).
- **오류 재현**: Stage 2.5.1 요약의 `no_target_sequence_match_in_cif 907회`와 고유 활동 `129건`은 같은 분모의 짝이 아니었다. 907은 **invalid 활동 369건**의 `strict_3d_reason_summary` 합(고유 활동 119건)이고, 129건은 valid 37 + invalid 369 전체 406건 기준(valid 10건의 secondary non-valid hit 11회 포함, summary/hit 모두 918회)이다.
- **교정 원장**: 전체 406건 기준 activity reason summary 합 1178회 (invalid-only 1167회 + valid secondary 11회), 저장된 record_reason_counts 합 1204회(invalid-only + valid 37), 비교 hit 총 969회. 사유가 하나도 없는 활동은 27건(모두 valid), 다중 사유 활동은 5건(invalid; `ligand_element_composition_mismatch` + `no_target_sequence_match_in_cif`)이다.

| reason | 저장 값 | summary all occ/acts | summary invalid occ/acts | summary valid-secondary occ/acts | hit occ/acts | activity 분모 |
|---|---|---|---|---|---|---|
| `no_target_sequence_match_in_cif` | 907 | 918/129 | 907/119 | 11/10 | 918/129 | 406 전체 / 369 invalid |
| `no_ligand_pdb_mapping` | 246 | 246/246 | 246/246 | 0/0 | 0/0 | 406 전체 / 369 invalid |
| `ligand_element_composition_mismatch` | 10 | 10/5 | 10/5 | 0/0 | 10/5 | 406 전체 / 369 invalid |
| `no_ligand_contacting_chain_sequence_match` | 4 | 4/4 | 4/4 | 0/0 | 4/4 | 406 전체 / 369 invalid |
| `valid_strict_3d_ligand_target_contact` | 37 | 0/0 | 0/0 | 0/0 | 37/37 | 406 전체 / 369 invalid |

| validity | 사유 조합 | 활동 수 | 전체 406 비율 | invalid 369 비율 |
|---|---|---|---|---|
| valid | (no reason summary) | 27 | 6.65% | - |
| valid | no_target_sequence_match_in_cif | 10 | 2.463% | - |
| invalid | no_ligand_pdb_mapping | 246 | 60.591% | 66.667 |
| invalid | no_target_sequence_match_in_cif | 114 | 28.079% | 30.894 |
| invalid | ligand_element_composition_mismatch + no_target_sequence_match_in_cif | 5 | 1.232% | 1.355 |
| invalid | no_ligand_contacting_chain_sequence_match | 4 | 0.985% | 1.084 |

| 다중 사유 activity_id | validity | 사유별 횟수 | summary 합 | 비교(hit) 수 |
|---|---|---|---|---|
| 16914316 | False | ligand_element_composition_mismatch=2, no_target_sequence_match_in_cif=3 | 5 | 5 (valid 0, non-valid 5) |
| 16914358 | False | ligand_element_composition_mismatch=2, no_target_sequence_match_in_cif=3 | 5 | 5 (valid 0, non-valid 5) |
| 16914419 | False | ligand_element_composition_mismatch=2, no_target_sequence_match_in_cif=3 | 5 | 5 (valid 0, non-valid 5) |
| 16914604 | False | ligand_element_composition_mismatch=2, no_target_sequence_match_in_cif=9 | 11 | 11 (valid 0, non-valid 11) |
| 16915302 | False | ligand_element_composition_mismatch=2, no_target_sequence_match_in_cif=3 | 5 | 5 (valid 0, non-valid 5) |

| 활동별 비유효 비교(hit) 수 | valid 활동 수 | invalid 활동 수 |
|---|---|---|
| 0 | 27 | 246 |
| 1 | 9 | 53 |
| 2 | 1 | 15 |
| 3 | 0 | 2 |
| 4 | 0 | 7 |
| 5 | 0 | 5 |
| 6 | 0 | 2 |
| 7 | 0 | 5 |
| 8 | 0 | 2 |
| 10 | 0 | 8 |
| 11 | 0 | 1 |
| 15 | 0 | 5 |
| 19 | 0 | 5 |
| 35 | 0 | 13 |
| **합계** | **37** | **369** |

- **비교별 횟수(valid hit 포함)**: valid 활동 37건은 모두 valid hit 1회씩(37 hits), 그중 10건은 비유효 hit 1~2회를 추가로 가진다(총 11 hits). invalid 활동 369건은 valid hit 0회, 비유효 hit 0~35회(총 932 hits; 0회 246건, 1회 53건, 2회 15건 등). 따라서 비교 분모는 969 = 37 valid + 932 non-valid이고 활동 분모 406과 별개다.
- **결론·G4 판정 영향**: 보고 층위의 분자/분모 오류만이며 **없음**. `audit_status=READY_FOR_CENTRAL_REVIEW`, `g4_gate_result=BLOCKED`, valid 37 records/18 PDBs/18 IKs, ChEMBL kept 15/conflict 3/clean 0, 신규 적격 0, 기존 Ki 2/200·Kd 0/200, 부족분 Ki 198·Kd 200은 모두 그대로다 (변경 여부: Reporting-layer numerator/denominator error only. Correcting the ledger leaves all frozen counts, leakage verdicts, eligible addition=0, shortfalls, and G4_STATUS=BLOCKED unchanged.).

### 2.3 ChEMBL 37 → 15 → clean 0 분리

- ChEMBL_37 라이선스는 **CC BY-SA 3.0**로 동결 G4 whitelist에서 **부적격**이다. 원장: raw activities 2064, assays 48, Kd strict 406, Ki 0, IC50 excluded 660 (IC50 대체 0). strict-3D valid 37 records / 18 PDBs / 18 IKs.
- dedup: input 37 → groups 18 → kept 15 / conflicts 3; kept unique ligands 15, targets 2, documents 1. clean group **0** (binding-site identity>=0.40 flag **15**/15).
- LIT-PCBA는 친화도 출처가 아니라 leakage reference로만 사용했고, ChEMBL 15개 후보는 exact 0 / Tanimoto>=0.85 0 (max 0.7727), 회수 BindingDB 320 후보는 exact 482 / Tanimoto 643이지만 new clean2에는 0이었다.
- 신규 적격 증가분은 **0**이다. 라이선스를 owner가 예외 허용하더라도 clean group이 0이므로 ChEMBL은 G4 부족분을 줄이지 못한다.

### 2.4 출처 비교표

| source | 공식 URL | 라이선스/약관 | 버전/시점 | 검증 범위/분모 | 계약 상태 | 실제 확인 결과 | 판정 |
|---|---|---|---|---|---|---|---|
| BindingDB_direct | https://www.bindingdb.org/rwd/bind/info.jsp | Curated direct records: CC BY 4.0; page notes imported ChEMBL data CC BY-SA 3.0 | BindingDB_All_202612 TSV zip (SHA256 35d5...); curated direct CC-BY subset; 2026-12-27/28 audit run; cached source manifest 2026-12-27 | raw archive rows+hash, direct CC-BY filter, 9,999 Tier-A numeric rows, strict-3D 568 rows, recovered groups/clean/exposure, P0 rows; 93,088 direct rows; 9,999 Tier-A numeric rows; 9,967 RDKit-valid; 568 strict rows; 381 kept groups; 6 clean | ALLOWED (BindingDB_direct) | 93,088 direct rows -> 9,999 Tier-A numeric -> 9,967 RDKit-valid -> 568 strict-3D rows/565 PDBs -> 381 kept groups -> 6 clean (4 baseline overlap + 2 new) | keep_only_after_source_invariant_qualification; 2 new rows are dev, not formal eval |
| RCSB_PDB | https://www.rcsb.org/ | CC0 1.0 | PDB/CCD snapshot caches; components.cif.gz SHA256 25d21514...; 565 CIFs; 2026-12-27/28 audit run; CIF/CCD hashes verified locally | CCD descriptors/formula/InChIKey + PDB ligand copies heavy-atom 3D + sequence/contact validation; no new affinity values; 565 candidate PDBs; 581 synthetic records; 553 valid / 28 invalid; 548 valid rows; 540 PDBs; 329 IKs | ALLOWED_STRUCTURE_ONLY (RCSB_PDB) | 565 candidate PDBs / 581 synthetic records / 553 valid records / 548 rows / 540 PDBs / 329 IKs | keep_as_3D_evidence_only |
| ChEMBL_37 | https://www.ebi.ac.uk/chembl/ | CC BY-SA 3.0 Unported (ChEMBL about page cached); EBI Terms of Use | ChEMBL_37 (release 2026-05-01); cached API snapshot; 2026-12-27/28 audit run; license/status/api artifacts cached 2026-12-27 | raw activity filter 2,064 -> 406 Kd; strict-3D 406 -> 37 records/18 PDBs/18 IKs; dedup 18 -> 15+3 conflicts; leakage/clean/exposure; contract license check; 2,064 activities; 48 B assays; 406 Kd strict numeric; 37 strict valid records; 18 groups; 15 kept; 3 conflicts; 0 clean | REJECTED_BY_FROZEN_WHITELIST (ChEMBL is not allowed) | 2,064 activities / 48 assays / 207 IKs / 7 targets / 1 document -> 406 Kd strict numeric (Ki=0, IC50=660 excluded) -> 37 strict-3D records / 18 PDBs / 18 IKs -> 18 groups -> 15 kept / 3 conflicts -> 0 clean / 15 binding-site flagged | do_not_use_under_frozen_contract; no owner-approved promotion |
| LIT-PCBA | https://github.com/HY-Lee-Lab/LIT-PCBA | Public academic benchmark cache; no explicit commercial license confirmed in this run | Frozen local LIT-PCBA cache; 10 targets / 20 files; 2026-12-27/28 audit run; reused frozen cache (no new license fetch) | leakage-reference ligand scan only (ECFP4 Tanimoto >=0.85 and exact canonical SMILES/InChIKey); not affinity evidence; 10 targets, 20 files, 1,565,523 ligands; recovered scan 320 IKs -> 482 exact/643 Tanimoto; ChEMBL scan 15 IKs -> 0/0 | NOT_AN_AFFINITY_SOURCE; used only as leakage reference in frozen audit | 10 targets, 20 files, 1,565,523 ligands; recovered BindingDB scan 482 exact / 643 Tanimoto>=0.85; ChEMBL scan 0 exact / 0 Tanimoto>=0.85 (max 0.7727) | leakage_only_no_promotion |
| Guide_to_Pharmacology_GtoPdb | https://www.guidetopharmacology.org/ | Database ODbL 1.0; contents CC BY-SA 4.0; downloads require registration/agreement; commercial organisations pay access fees | Not acquired; terms/about page only; 2026-12-27 cached source inspection | license/terms page review only; no downloads, no affinity ledger; 0 records acquired | OUTSIDE_FROZEN_WHITELIST (proposal only) | not acquired / no activity ledger built | out_of_contract_proposal_only_no_application |
| DrugBank | https://go.drugbank.com/ | Academic license free only for eligible academic users; commercial license paid; Open Data subset includes CC BY-NC 4.0 and selected CC0 | Not acquired; license/terms page only; 2026-12-27 cached source inspection | license/terms page review only; no downloads, no affinity ledger; 0 records acquired | OUTSIDE_FROZEN_WHITELIST (proposal only) | not acquired / no activity ledger built | out_of_contract_proposal_only_no_application |
| BioLiP | https://zhanggroup.org/BioLiP/ | Free for non-commercial research use (cached BioLiP3 page) | BioLiP3 page inspected only (not acquired); 2026-12-27 cached source inspection | terms page review only; no downloads, no affinity ledger; 0 records acquired | OUTSIDE_FROZEN_WHITELIST (proposal only) | not acquired / no activity ledger built | out_of_contract_proposal_only_no_application |
| PubChem | https://pubchem.ncbi.nlm.nih.gov/ | NCBI policies: US Gov content public domain with attribution; site includes third-party copyrighted content with ownership restrictions | PUG REST CID metadata snapshot 2026-12-27; 2026-12-27 | auxiliary CIDs 44593548/11413609 formula/SMILES/InChIKey/IUPAC only; SID endpoint errors; no affinity records; 2 CIDs verified; 0 affinity records | OUTSIDE_FROZEN_WHITELIST (auxiliary metadata only) | P0 CIDs 44593548/11413609 metadata verified; SID endpoint errors | metadata_auxiliary_only_no_whitelist_change |
| PDSP | https://pdspdb.unc.edu/pdspWeb/ | Not verified; access page unavailable | Not verified; access page anomaly; 2026-12-27 attempt | access/terms attempt only; no data; 0 records acquired | NOT_VERIFIED / OUTSIDE_WHITELIST | no data | do_not_use |
| Binding_MOAD | https://bindingmoad.org/ | Not verified | Not verified; endpoint anomaly; 2026-12-27 attempt | access/terms attempt only; no data; 0 records acquired | NOT_VERIFIED / OUTSIDE_WHITELIST | no data | do_not_use |
| HiQBind | https://zhanggroup.org/HiQBind/ | Not verified in this run | Not audited; not audited | outside whitelist; not acquired; 0 records acquired | OUTSIDE_FROZEN_WHITELIST (not audited) | none | out_of_contract_proposal_only_no_application |
| PDBbind | http://www.pdbbind.org.cn/ | Not verified in this run; historically academic registration/commercial licensing | Not audited; not audited | outside whitelist; not acquired; 0 records acquired | OUTSIDE_FROZEN_WHITELIST (not audited) | none | out_of_contract_proposal_only_no_application |

### 2.5 G4 진입 조건표·부족분 시나리오

| scenario | 공식 eval Ki | 공식 eval Kd | 신규 적격 Ki(참고) | Ki 부족분 | Kd 부족분 | G4 |
|---|---|---|---|---|---|---|
| S0_frozen_contract_baseline | 2 | 0 | 0 | 198 | 200 | BLOCKED |
| S1_recovered_new2_counted_total_not_formal_eval | 2 | 0 | 2 | 198 | 200 | BLOCKED |
| S2_upper_bound_new2_all_moved_to_independent_eval | 4 | 0 | 2 | 196 | 200 | BLOCKED |
| S3_waive_chembl_license_counterfactual | 2 | 0 | 0 | 198 | 200 | BLOCKED |

| 조건 | 현재 | 충족 |
|---|---|---|
| Tier-A_Strict independent_eval >= 200 for Kd or Ki | Ki 2/200, Kd 0/200 | False |
| Tier-A strict numeric Kd/Ki with direct source, conditions, 3D, dedup | 3 baseline Tier-A records (2 eval Ki, 1 train Ki); recovered 2 new Ki source-unverified/dev | False |
| Zero leakage (full-chain/binding-site/ligand/PDB) | baseline clean groups clean; ChEMBL 15/15 flagged; new2 clean for materialized flags but source-invariant gate unresolved | False |
| License whitelist frozen contract | only BindingDB_direct CC BY 4.0 and RCSB_PDB CC0 allowed | True |
| Zero sealed/locked exposure and non-sealing guard | locked_v1 absent; new2 PDBs exposure zero across training/eval/docking/scope/locked | True |
| Official K=101 frozen | K=101 remains | True |

- **실제 차단 근거**: 정지 split 기준 Ki 198 / Kd 200 부족. new2를 모두 eval로 옮기는 최상한 가정도 Ki 196 / Kd 200 부족. ChEMBL은 라이선스+leakage 이중 차단으로 0.
- **우선순위**: (1) ChEMBL은 재시도 비용 대비 효용 0이므로 종료; (2) BindingDB recovered 2건은 원 논문 1d/2a 명칭·source invariant 확인 없이는 승격 금지(확인되어도 dev 2건, 부족분 해소 미미); (3) 200건 규모 확보는 현 whitelist 안에서 불가능하므로 owner의 명시적 whitelist/전략 결정 또는 새 적격 출처 승인 없이는 G4를 닫을 수 없다.

### 2.6 별도 제안 섹션 (허용 목록 밖 출처 — 승인 없이 적용 금지)

동결 계약과 official K=101은 변경하지 않는다. 아래는 **proposal only**이며 어떤 데이터도 G4 증거로 반입하지 않았다.

- **ChEMBL_37** — `DO_NOT_ADOPT`: CC BY-SA 3.0 fails whitelist; even if license waived, 15/15 kept groups flagged; adds 0 clean Tier-A.
- **GtoPdb** — `OWNER_DECISION_REQUIRED_BEFORE_ANY_ACQUISITION`: ODbL/CC BY-SA + registration/commercial fee; no data verified.
- **DrugBank** — `OWNER_DECISION_REQUIRED_BEFORE_ANY_ACQUISITION`: Academic/commercial license split; Open Data subset CC BY-NC/selected CC0; no data verified.
- **BioLiP** — `OWNER_DECISION_REQUIRED_BEFORE_ANY_ACQUISITION`: Non-commercial research restriction and third-party aggregated provenance; no data verified.
- **PubChem** — `AUXILIARY_METADATA_ONLY`: US Gov/third-party mixed policy; useful for P0 identity only, not new affinity rows.
- **PDSP/BindingMOAD/HiQBind/PDBbind** — `REJECT_OR_UNVERIFIED`: Endpoint/site anomaly or terms/data not verified; cannot support eligible increase.

확보 전략·비용 대비 우선순위 (모두 미적용 제안):

| source | 예상 증거량 | 비용/노력 | 리스크 | 권장 |
|---|---|---|---|---|
| BindingDB_direct | 현 동결 split에서 공식 eval 증가 0; 회수 2건은 source-invariant 미확인/dev(최상한 가정 Ki 4/200, 그래도 196 부족) | 자료 확보 비용 없음(이미 보유·검증); 원 논문 1d/2a 명칭 확인에는 기관/출판사 접근 비용 | 원 논문·source invariant 미확인, dev split 고정, 200건 규모와 무관 | whitelist 유지; 2건은 공식 승격 금지(prospective protocol/논문 확인 전 dev); 200건 전략은 별도 필요 |
| RCSB_PDB | 친화도 0건(구조·3D 증거 전용); 기존 565 PDB 후보 검증에 기여 | 저비용(CC0, 기존 cache 재사용) | 매우 낮음(CC0)이나 친화도 수치 부재 | 구조 증거로만 유지; affinity source로 확장 금지 |
| ChEMBL_37 | 라이선스 예외 시에도 clean 0(15/15 binding-site flagged); 적격 증가 0 | 추가 비용 없음(기수집); 재검증해도 실익 없음 | CC BY-SA 3.0 copyleft/whitelist 위반 + binding-site 누출 | DO_NOT_ADOPT; 종료 |
| LIT-PCBA | 친화도 0건(leakage reference 전용) | 저비용(기존 cache); 신규 라이선스 확인 필요 | 학술용/명시 commercial license 미확인; affinity 증거 아님 | leakage reference로만 유지 |
| Guide_to_Pharmacology_GtoPdb | 미확인(미수집); 정량 친화도 잠재력 있으나 라이선스/등록·유료 접근 선행 필요 | 높음(등록/동의, commercial fee 가능, ligand/3D mapping 필요) | whitelist 밖(ODbL/CC BY-SA), 등록·요금, provenance/3D 누출 검증 부담 | OWNER_DECISION_REQUIRED; 명시 승인·라이선스 검토 전 수집·반입 금지 |
| DrugBank | 미확인(미수집); 약물-표적 정량 데이터 잠재력 있으나 대부분 라이선스 제한 | 높음(기관/상업 라이선스, 계정·등록) | Academic/commercial 라이선스 분리, Open subset도 CC BY-NC/부분 CC0 | OWNER_DECISION_REQUIRED; 낮은 우선순위(상업/재배포 제약) |
| BioLiP | 미확인(미수집); 구조 기반 binding annotation 중심으로 정량 Kd/Ki 대규모 부족 가능 | 중/고(비상업 조건·제3자 집계 provenance·3D mapping) | 비상업 연구 제한, 제3자 데이터 출처 혼재 | OWNER_DECISION_REQUIRED; 낮은 우선순위(정량 affinity 원출처 아님) |
| PubChem | 보조 메타데이터만; 새 친화도 원장 0 | 저비용(이미 2 CID 메타데이터 캐시) | 미국 정부/제3자 혼재 정책, SID API 오류 | AUXILIARY_METADATA_ONLY; whitelist 변경 금지 |
| PDSP | 미확인(접근 이상) | 미확인 | 접근/약관 미검증 | REJECT_OR_UNVERIFIED |
| Binding_MOAD | 미확인(접근 이상) | 미확인 | 접근/약관 미검증 | REJECT_OR_UNVERIFIED |
| HiQBind | 미확인(미감사) | 미확인 | whitelist 밖, 미검증 | OUT_OF_CONTRACT; 승인 전 미사용 |
| PDBbind | 미확인(미감사); 과거 academic/commercial 라이선스 | 중/고(등록·라이선스·3D mapping) | whitelist 밖, 라이선스 미검증 | OUT_OF_CONTRACT; 승인 전 미사용 |

Owner 결정 필요 항목:
- Whether to keep the frozen two-source whitelist strictly (default: yes) or approve an explicit amendment for any additional source; an amendment cannot retroactively change frozen Stage 2.5/2.5.2 baseline evidence.
- If BindingDB row source-invariant verification is to be revisited, authorize primary paper access/institutional retrieval to confirm row 410527 (`1d`) and row 410529 (`2a`, L-257) ligand labels and stereochemistry; do not promote new2 before that.
- Any future recovered-row acceptance must use a prospective, frozen split protocol; do not silently move dev rows into independent_eval.
- Do not substitute IC50, non-numeric, censored, or non-whitelisted records.

- 승인 기대효과: No currently identified approved source closes the 198 Ki / 200 Kd shortfall; even upper-bound recovered new2 would leave Ki 4/200 (shortfall 196). G4 remains BLOCKED under all current scenarios.

## 3. 산출물·한계·non-sealing 선언

- `audit_status=READY_FOR_CENTRAL_REVIEW`, `g4_gate_result=BLOCKED`, `p0_fail_closed_pass=True`, `p1_fail_closed_pass=True`.
- claim_flags 모두 false; non-sealing / zero-torch / zero-network 런타임 검증 유지; locked_v1 미존재; K=101 유지; G4/G6 BLOCKED.
- 한계: (a) 원 논문 전문/보충자료는 publisher 403으로 접근 불가하여 1d/2a 원문 표기 미확인; (b) Nature/Springer 등 일부 외부 출처는 공식 페이지만 확인하고 원자료를 내려받아 검증하지 않음; (c) BindingDB의 `|r|` 공식 의미는 공식 문서/소스에서 확인하지 못해 RDKit/CXSMILES 및 실증 비교로만 보고; (d) P0 population 분류는 제공 키/원본 SMILES 기준이며 모든 93,088행의 화학물질 재검증은 아님.
- 재현: `python3 benchmarks/docking_search_v2/step11_stage2_5_3_w1_p0_p1_audit.py`; 테스트: `python3 -m pytest -q tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py`.
