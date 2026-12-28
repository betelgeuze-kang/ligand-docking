# Stage 2.5.9 W2 · M56_A02/N01 기대 라벨 독립 외부근거 감사 사전 프로토콜

- 단계/워커: Stage 2.5.9 / W2
- 상태: `FROZEN_BEFORE_EXTERNAL_EVIDENCE_RETRIEVAL`
- 기준 커밋: `2aae6473d1946b2a54558c3c481135b2454960b3`
- 기록 시각(UTC): `2026-12-28T07:59:24Z`
- 프로토콜 JSON: `evidence_eligibility_protocol.json` (SHA-256 `9540c33950f77aa1ffda15c97da9eec6c2cea7acec7bb926853a4031f6a69bc7`)

## 1. 목적과 경계

동결된 M56 두 쌍의 기대 라벨을 W3 또는 기존 기하 계산과 독립적인 **외부 공개 근거**로만 감사한다.

| 쌍 | 구조 | 선택 리간드 | 동결 기대 라벨 |
|---|---|---|---|
| `M56_A02` | `33GZ` / `33HA` (human DHX8, Q14562) | `A1KNR` / `A1KNS` | `UNKNOWN_AMBIGUOUS_LIGAND_POSITION` |
| `M56_N01` | `36EO` / `12FO` (KRAS G12V, P01116) | `A1DNN` / `GCP` | `DOMAIN_ALIGNED_NO_POCKET_OVERLAP` |

- 동결 입력 커밋: M56 사전등록 `4da9645015788d526658416db2e7c92f1bfa4626`, 제출 `fa609dae888336e0934662c78157ac05c1221c32`, 직전 W3 `5c047bdc45ea5e5f7c5b705f5582ab9a90381bbe`.
- M56 `pre_registration.json`, `pair_results.tsv`, `all_position_ledger.tsv`, `panel_summary.json`의 SHA-256을 프로토콜 JSON에 고정했다.
- 동결 기대 라벨, 8쌍, 88위치, 기존 M56/M55 원장·분모, 공식 K=101, G4/G6/R4.1 차단을 변경하지 않는다.
- 목적은 라벨을 새로 정의하는 것이 아니라 외부 근거가 동결 기대 라벨을 지지·반박·미확인 중 어디에 두는지 감사하는 것이다.
- W3 또는 W2의 기하 계산, 접촉·포켓 겹침·RMSD 재계산, 기존 계산 출력은 정답 근거로 사용하지 않는다. 기하 출력은 필요 시 분모/맥락 대조에만 쓰고 외부 진술과 분리한다.
- 이 프로토콜 파일을 로컬 커밋한 뒤에만 외부 자료를 조회한다.

## 2. 적격 외부 근거

| 등급 | 자료 | 결정적 근거 가능 | 비고 |
|---|---|---|---|
| 1 | 동료심사 원논문·저자 원고·출판사/PMC 전문, 공개 보충자료·정정 | 예 | 가장 우선 |
| 2 | 공식 wwPDB/RCSB/PDBe/PDBj 항목, 원문 인용·실험 메타데이터·사슬/리간드·결합부위 주석·검증 보고서 | 예 | 저자 제공 주석이며, 주석 부재는 모호성의 증거가 아님 |
| 3 | UniProt/ChEMBL/PubChem/Europe PMC/NCBI/Crossref의 1차 원천 연결 레코드 | 단독으로는 아니오 | 원 논문·공식 PDB·직접 실험 근거를 드러낼 때만 보조 |
| 4 | 프리프린트·학회 초록·학위논문·공개 특허 | 단독으로는 아니오 | 상태를 명시하고 보조/불확실성 기록에만 사용 |
| 5 | 리뷰·2차 해설·데이터베이스 요약 | 아니오 | 배경 추적용, 1차 인용을 우선 |

부적격/비증거: 비공개 자료, 자격증명·로그인·페이월 우회, Sci-Hub 계열, 기존 W2/W3 기하 계산, 자체 재계산, 자동 요약·블로그·마케팅, 출처 없는 기억·식별자. 공개 식별자(PMID/DOI/PDB/UniProt/CCD 등)만 조회하고 공개 URL만 사용한다.

### 접근·스냅샷 규칙

- 요청은 호스트당 초당 1회 이하로 제한하고 일시적 오류만 재시도한다.
- 각 출처에 URL·최종 URL·HTTP 상태·접근 수준(`FULL_TEXT`, `ABSTRACT_ONLY`, `METADATA_ONLY`, `RESTRICTED`)·UTC 검색 시각·본문/스냅샷 SHA-256 또는 짧은 발췌문 해시를 기록한다.
- 페이월/403/401은 `INACCESSIBLE_RECORDED`로 남기고 우회하지 않는다.
- 저작권을 고려해 전문 전체를 증적에 복제하지 않고, 판단에 필요한 짧은 인용·표·그림·절 위치와 출처 식별자를 기록한다.

## 3. 직접성 등급

- `DIRECT_EXACT`: 정확한 PDB·리간드 CCD·단백질/도메인·역할/부위를 직접 연결한 원논문 진술·그림/표·공식 레코드.
- `DIRECT_PROTEIN_LIGAND`: 정확한 단백질·리간드 또는 해당 PDB 구조에 대한 직접 실험 근거이나 사슬/부위 세부가 한 문장에 없음.
- `INFERRED_SINGLE_STEP`: 명명된 1차 사실에서 한 단계 추론(예: PDB CCD 동의어로 GNE-6226↔A1DNN 연결). 추론 단계를 명시한다.
- `INDIRECT`: 동종 단백질/유사체/다른 구조/2차 문헌만 있어 결정적 결론에 불충분.
- `NONE`: 적격 근거 없음.

결정적 주장의 지지는 적격 원논문 또는 공식 PDB 레코드의 `DIRECT_EXACT`/`DIRECT_PROTEIN_LIGAND`, 또는 명시적 단계가 기록된 `INFERRED_SINGLE_STEP`만으로 인정한다. 초록만, PDB 메타데이터만, 리뷰/2차/프리프린트만으로는 결정적 지지가 아니다.

## 4. 주장 행렬 (총 11개, 결정적 7개)

### M56_A02 — 기대 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`

- `A02-C1` (결정적): 33GZ=human DHX8 + compound 15/A1KNR(+ADP), 33HA=human DHX8 + compound 26/A1KNS(+ADP); 리간드 CCD↔논문 화합물 동일성.
- `A02-C2` (결정적): 화합물 15·26의 실제 DHX8 결합 부위/포켓(ATP·RNA 경쟁 여부, 동일/상이 부위 포함).
- `A02-C3` (결정적): 33GZ–33HA 사이 리간드 결합 위치 대응이 외부 근거상 실제로 모호/미결정인지.
- `A02-C4` (비결정적): 네 사슬 A–D, 사슬별 리간드 복사본, 결정학적 동등 복사본인지 별개 기능 부위인지.
- `A02-C5` (비결정적): 원논문의 결합제/구조·위치 모호성·선택성 관련 명시적 진술.

### M56_N01 — 기대 `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`

- `N01-C1` (결정적): 36EO=KRAS G12V+GNE-6226/A1DNN, 12FO=KRAS G12V+GMPPCP/GCP(및 동반 리간드 A1DI4 등); 단백질 도메인·리간드 동일성.
- `N01-C2` (결정적): A1DNN/GNE-6226의 KRAS 결합 포켓(예: switch-II/알로스테릭 부위와 잔기).
- `N01-C3` (결정적): GCP/GMPPCP가 KRAS 구아닌 뉴클레오티드 포켓에 결합한다는 근거와 A1DNN 부위와의 관계.
- `N01-C4` (결정적): 선택 리간드 A1DNN과 GCP의 부위가 생화학·구조적으로 별개/비겹침 포켓이라는 근거(같은 포켓이 아님).
- `N01-C5` (비결정적): 사슬·리간드 역할 매핑, 동반 리간드(GDP/Mg, A1DI4/AMG 410, Mg/SO4) 및 대안 페어링·사슬 매핑.
- `N01-C6` (비결정적): GNE-6226·AMG 410의 생물학적 역할(pan-KRAS 억제, active/inactive 상태 등)과 선택 GCP 비교와의 정합성.

## 5. 판정 규칙

- 주장 상태: `SUPPORTED_DIRECT`, `SUPPORTED_INFERRED`, `CONFLICTING_EVIDENCE`, `INSUFFICIENT_EVIDENCE`, `INACCESSIBLE_RECORDED`, `NOT_APPLICABLE`.
- 직접 충돌: 적격 1차 출처끼리 직접 충돌하거나 공식 레코드와 원논문이 직접 충돌하면 `CONFLICTING_EVIDENCE`; 어느 한쪽을 임의로 선택하지 않고 쌍 판정은 `CONFLICTING_EXTERNAL_EVIDENCE_UNKNOWN`.
- 결정적 주장 누락/비접근/간접근거만 있으면 `INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN`; 접근 제한은 `INACCESSIBLE_RECORDED`로 남긴다.
- 쌍 판정:
  - `EXPECTED_LABEL_SUPPORTED_BY_EXTERNAL_EVIDENCE`: 모든 결정적 주장이 지지되고 직접 충돌 없음.
  - `EXPECTED_LABEL_CONTRADICTED_BY_EXTERNAL_EVIDENCE`: 최소 하나의 결정적 주장이 적격 1차 근거로 직접 반박되고 같은 주장에 경쟁 직접 지지가 없음.
  - `CONFLICTING_EXTERNAL_EVIDENCE_UNKNOWN`: 직접 지지와 반박이 공존하거나 적격 출처끼리 충돌.
  - `INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN`: 결정적 주장 중 미확인/비접근/간접만 존재.
- 동결 기대 라벨 자체는 판정 대상이며 판정 근거가 될 수 없다. 결론은 제안/감사 상태일 뿐 라벨·규칙·분모를 수정하지 않는다.

## 6. 성공·기권·실패 분모

- 감사 단위: 구조 쌍 2개(`M56_A02`, `M56_N01`). 하위 주장 행 11개, 결정적 주장 7개.
- 성공 조건: 프로토콜 선동결, 동결 입력 해시/커밋/8쌍·88위치 보존, 모든 근거 행의 출처·식별자·URL·시각·접근 수준·해시·위치·직접성·지지/충돌 기록, 11개 주장 및 7개 결정적 주장 전부에 명시적 상태, 오프라인 결정적 재구성·CLI 검증·제로토치/무네트워크 테스트 통과, 미확인은 UNKNOWN으로 유지.
- 기권 조건: 동결 입력 불일치, 중복/누락 ID·매핑·출처·해시, 결정적 주장 미확인, 직접 충돌, 접근 제한으로 대체 불가.
- 실패 보고: 미해결 주장은 사유와 시도한 공개 출처를 남긴다. 초록·메타데이터·리뷰·기하 근거만으로 결정적 지지로 승격하지 않는다.

## 7. 사전 고정 공개 조회 범위

- 고정 메타데이터의 식별자: 33GZ/33HA DOI `10.1021/acs.jmedchem.6c02973`, PMID `43146875`; 36EO DOI `10.1021/acs.jmedchem.6c02035`, PMID `43125370`; 12FO DOI `10.1158/0008-5472.CAN-26-3067`, PMID `43109609`.
- 조회 채널: PubMed/Europe PMC/PMC 원문·저자 원고, DOI/Crossref/출판사 공개 논문·보충자료, RCSB/wwPDB/PDBe 공식 항목·mmCIF 메타데이터·검증 보고서, 필요 시 UniProt/ChEMBL/PubChem 공개 연결 레코드.
- 검색어: 정확한 PMID/DOI·제목, PDB ID 4개, compound 15/26·DHX8·RNA-competitive, GNE-6226/A1DNN·AMG 410/A1DI4·GMPPCP/GCP·KRAS G12V·switch-II pocket.
- 중지 규칙: 11개 주장 각각에 적격 결정적 출처가 확보되거나 접근 가능한 공개 출처가 소진(초록/페이월/불가 기록)될 때까지. 접근 제한 우회 금지.

## 8. 출력 계약

- 증적: `source_registry.tsv`, `claim_evidence.tsv`, `external_evidence_audit.json`, `REPORT.ko.md`, `sha256_manifest.json`.
- 모든 출처는 공개 URL·PMID/DOI/PDB/CCD·검색 시각·접근 수준·해시와 함께 기록하고, 11개 주장과 7개 결정적 주장의 상태를 빠짐없이 표시한다.
- 기존 동결 라벨·8쌍/88위치·공식 K=101·G4/G6/R4.1 차단은 변경하지 않는다.
