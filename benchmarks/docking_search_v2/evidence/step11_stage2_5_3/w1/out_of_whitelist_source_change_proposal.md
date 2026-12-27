# Stage 2.5.3 W1 — 허용 출처 밖 변경 제안서 (PROPOSAL ONLY, 미적용)

상태: **PROPOSAL ONLY / OWNER APPROVAL REQUIRED / NOT APPLIED**

동결 Protocol v2.2와 G4 계약의 whitelist(`BindingDB_direct` CC BY 4.0, `RCSB_PDB` CC0 1.0)는 변경하지 않는다. 이 문서는 참고·결정 요청용이며 어떤 데이터도 G4 Tier-A에 반입·승격하지 않았다.

## 1. 현재 계약 내 결론

- 기존 공식 Tier-A Strict: Ki 2/200 (동일 DOI·리간드), Kd 0/200 → G4 **BLOCKED**.
- 신규 적격 증가분: **0** (ChEMBL은 라이선스 + binding-site leakage 이중 차단, 회수 BindingDB 2건은 source 미검증/dev).
- 허용 목록 안에서 200건 규모를 채울 수 있는 경로는 확인되지 않았다.

## 2. 출처별 제안

| source | 제안 상태 | 판단 |
|---|---|---|
| ChEMBL_37 | `DO_NOT_ADOPT` | CC BY-SA 3.0 fails whitelist; even if license waived, 15/15 kept groups flagged; adds 0 clean Tier-A. |
| GtoPdb | `OWNER_DECISION_REQUIRED_BEFORE_ANY_ACQUISITION` | ODbL/CC BY-SA + registration/commercial fee; no data verified. |
| DrugBank | `OWNER_DECISION_REQUIRED_BEFORE_ANY_ACQUISITION` | Academic/commercial license split; Open Data subset CC BY-NC/selected CC0; no data verified. |
| BioLiP | `OWNER_DECISION_REQUIRED_BEFORE_ANY_ACQUISITION` | Non-commercial research restriction and third-party aggregated provenance; no data verified. |
| PubChem | `AUXILIARY_METADATA_ONLY` | US Gov/third-party mixed policy; useful for P0 identity only, not new affinity rows. |
| PDSP/BindingMOAD/HiQBind/PDBbind | `REJECT_OR_UNVERIFIED` | Endpoint/site anomaly or terms/data not verified; cannot support eligible increase. |

## 2b. 확보 전략·비용 대비 우선순위 (모두 미적용)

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

## 3. Owner 결정 필요 항목

- Whether to keep the frozen two-source whitelist strictly (default: yes) or approve an explicit amendment for any additional source; an amendment cannot retroactively change frozen Stage 2.5/2.5.2 baseline evidence.
- If BindingDB row source-invariant verification is to be revisited, authorize primary paper access/institutional retrieval to confirm row 410527 (`1d`) and row 410529 (`2a`, L-257) ligand labels and stereochemistry; do not promote new2 before that.
- Any future recovered-row acceptance must use a prospective, frozen split protocol; do not silently move dev rows into independent_eval.
- Do not substitute IC50, non-numeric, censored, or non-whitelisted records.

## 4. 승인 시 기대효과

No currently identified approved source closes the 198 Ki / 200 Kd shortfall; even upper-bound recovered new2 would leave Ki 4/200 (shortfall 196). G4 remains BLOCKED under all current scenarios.

## 5. 금지 사항

- 동의 없는 whitelist 확장, ChEMBL/기타 외부 출처의 G4 자동 승격, IC50 대체, 동결 baseline/증적 소급 수정, 새로운 dev 행의 임의 eval 이동은 금지한다.
- 본 제안서는 별도 owner 승인 전까지 적용되지 않으며, 승인 후에도 새 계약·증적 버전으로만 다룬다.
