# Stage 2.5.9 W2 · M56_A02/M56_N01 기대 라벨 외부 근거 독립 감사

- 작업: `p0_external_expected_label_audit_a02_n01` (`step11_stage2_5_9_w2_external_evidence_audit_v1`)
- 브랜치/시작 HEAD: `codex/step11-s25-w2-pockets-followup` / `2aae6473d1946b2a54558c3c481135b2454960b3`
- 사전등록 프로토콜: `873e10e7f7182bad89f6cf35887f8b241973feaa` (frozen 2026-12-28T07:59:24Z); 외부 자료 수집 전 커밋.
- 동결 M56: 8쌍/88위치, K=101, G4/G6/R4.1 BLOCKED, M56 기대 라벨 변경 없음.

## 1. 요약

- 원장 소스 스냅샷 46개 (HTTP {'200': 38, '403': 5, '503': 3}); 증거 항목 47개.
- 주장 11개 중 결정적 주장 7개, 비결정적 주장 4개; 상태 분포 `{"INACCESSIBLE_RECORDED": 5, "INSUFFICIENT_EVIDENCE": 2, "SUPPORTED_DIRECT": 1, "SUPPORTED_INFERRED": 3}`.
- 쌍별 판정 분포 `{"INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN": 2}`: 두 쌍 모두 `INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN`.
- M56_A02와 M56_N01의 동결 기대 라벨은 그대로 보존하며, 본 감사는 공식 라벨 변경이나 중앙 승인을 발행하지 않는다.
- 사전 고정 분모: 감사 대상 쌍 2/8 (동결 패널 88위치), 주장 11개(결정적 7개/비결정적 4개), 결정적 지지 2/7·접근불가 5/7·충돌 0/7; 미해결 주장 7/11; 기권 판정 2/2.
- 고정 성공/중단 기준: 동결 해시·8쌍/88위치 불변, 11주장(결정적 7) 전수 추적, 선언된 지지 규칙에서만 상태·판정 파생, 합법적 공개 채널 소진 시 중단(우회 금지), 입력·해시·분모 불일치는 실패 폐쇄. 상세 규칙은 `external_evidence_audit.json`의 `frozen_success_stop_and_denominator_policy`에 고정했다.

## 2. 쌍별 판정

| pair_id | query PDB / ligand | reference PDB / ligand | 동결 기대 라벨 | 판정 | 미해결 주장 |
|---|---|---|---|---|---|
| M56_A02 | 33GZ / A1KNR | 33HA / A1KNS | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN | A02-C2, A02-C3, A02-C4, A02-C5 |
| M56_N01 | 36EO / A1DNN | 12FO / GCP | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN | N01-C2, N01-C3, N01-C4 |

- 결정적 주장 상태만으로 판정한다: 모든 결정적 주장이 SUPPORTED이면 SUPPORTED, 하나라도 INSUFFICIENT/INACCESSIBLE이면 INSUFFICIENT, 직접 충돌이면 CONFLICTING, 직접 반증이고 경쟁 지지가 없으면 CONTRADICTED.
- `M56_A02` 결정적 주장 상태: `{"A02-C1": "SUPPORTED_INFERRED", "A02-C2": "INACCESSIBLE_RECORDED", "A02-C3": "INACCESSIBLE_RECORDED"}`; 비결정적 주장 상태: `{"A02-C4": "INSUFFICIENT_EVIDENCE", "A02-C5": "INSUFFICIENT_EVIDENCE"}`.
- `M56_N01` 결정적 주장 상태: `{"N01-C1": "SUPPORTED_INFERRED", "N01-C2": "INACCESSIBLE_RECORDED", "N01-C3": "INACCESSIBLE_RECORDED", "N01-C4": "INACCESSIBLE_RECORDED"}`; 비결정적 주장 상태: `{"N01-C5": "SUPPORTED_DIRECT", "N01-C6": "SUPPORTED_INFERRED"}`.

## 3. 주장별 근거 상태

| claim_id | pair_id | decisive | claim_status | directness | 지지 source | 시도 source | 미해결 사유 |
|---|---|---|---|---|---|---|---|
| A02-C1 | M56_A02 | true | SUPPORTED_INFERRED | INFERRED_SINGLE_STEP | S259-W2-030;S259-W2-031;S259-W2-035;S259-W2-036;S259-W2-039;S259-W2-040 | S259-W2-030;S259-W2-031;S259-W2-035;S259-W2-036;S259-W2-039;S259-W2-040 |  |
| A02-C2 | M56_A02 | true | INACCESSIBLE_RECORDED | NONE |  | S259-W2-002;S259-W2-003;S259-W2-020;S259-W2-022 | Primary DHX8 article full text/PDF and ACS OA URL returned HTTP 403; Europe PMC reports subscription-only with no PMCID/full text. Official PDB entry/CIF snapshots contain no _struct_site pocket annotation, and absence of site annotation is not proof of any site assignment. Accessible abstract is nondecisive, so actual binding-site details for compounds 15/26 remain unverified. |
| A02-C3 | M56_A02 | true | INACCESSIBLE_RECORDED | NONE |  | S259-W2-002;S259-W2-006;S259-W2-020 | Independent ambiguity/assignment evidence requires the primary DHX8 article or a primary site annotation; ACS/PDF pages returned HTTP 403 and no full text was available in Europe PMC/PMC. The abstract mentions only lead 54 and cannot establish or refute multi-site ambiguity for compounds 15/26. |
| A02-C4 | M56_A02 | false | INSUFFICIENT_EVIDENCE | DIRECT_EXACT |  | S259-W2-030;S259-W2-031 | Official PDB records directly show four DHX8 chains A-D, one A1KNR/A1KNS plus ADP copy mapped to each chain, and four author-defined monomeric assemblies (oper_expression 1), but they do not establish whether the four crystallographic copies are functionally equivalent sites or distinct functional sites; primary full text is inaccessible (HTTP 403). |
| A02-C5 | M56_A02 | false | INSUFFICIENT_EVIDENCE | INDIRECT |  | S259-W2-002;S259-W2-006;S259-W2-020 | Accessible publisher-deposited abstract describes DHX8 biaryl inhibitors and lead 54 CCT392916/MSC-2643 but does not name compounds 15/26 or state site ambiguity; primary full text was inaccessible (HTTP 403) and no equivalent open full text was found. |
| N01-C1 | M56_N01 | true | SUPPORTED_INFERRED | INFERRED_SINGLE_STEP | S259-W2-029;S259-W2-032;S259-W2-033;S259-W2-034;S259-W2-037;S259-W2-038;S259-W2-041 | S259-W2-029;S259-W2-032;S259-W2-033;S259-W2-034;S259-W2-037;S259-W2-038;S259-W2-041 |  |
| N01-C2 | M56_N01 | true | INACCESSIBLE_RECORDED | NONE |  | S259-W2-004;S259-W2-007;S259-W2-019 | Target ACS article landing page returned HTTP 403; Europe PMC reports subscription-only with no full text/PMCID. The Crossref publisher abstract mentions the switch-II pocket but is abstract-only and provides no exact A1DNN/GNE-6226 residue-level site annotation; no official _struct_site annotation exists in 36EO. Decisive pocket/residue claim remains unverified. |
| N01-C3 | M56_N01 | true | INACCESSIBLE_RECORDED | NONE |  | S259-W2-001;S259-W2-005;S259-W2-009;S259-W2-018 | AACR landing page and DOI resolver returned HTTP 403; Europe PMC reports subscription-only with no full text/PMCID. The Crossref publisher abstract states GDP(OFF)/GTP(ON) binding but is abstract-only and does not establish the GCP pocket residues or the relationship to A1DNN; no official _struct_site annotation exists in 12FO. Decisive claim remains unverified. |
| N01-C4 | M56_N01 | true | INACCESSIBLE_RECORDED | NONE |  | S259-W2-001;S259-W2-004;S259-W2-005;S259-W2-007 | AACR and ACS target-article pages returned HTTP 403 with subscription-only/no-PMC metadata; accessible publisher abstracts mention switch-II and GDP/GTP binding but are abstract-only and do not provide an independent direct non-overlap statement for A1DNN versus GCP. Own geometry recomputation is forbidden by the frozen protocol; decisive claim remains unverified. |
| N01-C5 | M56_N01 | false | SUPPORTED_DIRECT | DIRECT_EXACT | S259-W2-029;S259-W2-032;S259-W2-033 | S259-W2-029;S259-W2-032;S259-W2-033 |  |
| N01-C6 | M56_N01 | false | SUPPORTED_INFERRED | INFERRED_SINGLE_STEP | S259-W2-005;S259-W2-007 | S259-W2-005;S259-W2-007 |  |

- 결론: A02-C1(공식 PDB 제목+mmCIF+CCD의 단일 단계 추론)과 N01-C1(동일 방식의 단일 단계 추론)만 결정적 주장으로 SUPPORTED_INFERRED이며, 나머지 5개 결정적 주장(A02-C2, A02-C3, N01-C2, N01-C3, N01-C4)은 유료/403 차단으로 INACCESSIBLE_RECORDED이다. 따라서 두 쌍의 기대 라벨을 외부 근거로 확정하거나 반증할 수 없다.

## 4. 소스 접근 및 근거 추적

- 스냅샷 46개; 접근 수준 분포 `{"ABSTRACT_ONLY": 5, "ACCESS_BLOCKED_HTTP_403": 5, "FULL_TEXT": 1, "METADATA_AND_ABSTRACT": 9, "METADATA_ONLY": 2, "OFFICIAL_DATABASE_METADATA": 13, "SEARCH_METADATA_AND_ABSTRACTS": 8, "SERVICE_ERROR_HTTP_503": 3}`; 소스 분류 `{"official_pdb_record": 13, "primary_peer_reviewed_article": 6, "public_primary_database_record": 26, "review_or_secondary_commentary": 1}`.
- 403/503 오류 본문은 `.error` 파일로 보존했고 우회하지 않았다. 초록·메타데이터·2차 리뷰는 결정적 주장의 지지 근거로 승격하지 않았다.

| evidence_id | claim_id | source_id | source_name | locator | excerpt | excerpt_sha256(12) | directness | stance | decisive_support |
|---|---|---|---|---|---|---|---|---|---|
| EV-001 | A02-C1 | S259-W2-039 | rcsb_entry_33GZ.json | struct.title | Crystal structure of human DHX8 in complex with compound 15 and ADP | 310216af5dc4 | DIRECT_EXACT | SUPPORTING | true |
| EV-002 | A02-C1 | S259-W2-030 | rcsb_33GZ.cif.gz | _chem_comp loop: A1KNR non-polymer entry | A1KNR non-polymer | b58d7cad6cad | DIRECT_EXACT | SUPPORTING | true |
| EV-003 | A02-C1 | S259-W2-035 | rcsb_chemcomp_A1KNR.json | chem_comp.name / formula / synonyms | (2~{R})-2-[4-[2-ethyl-4-(propan-2-ylamino)phenyl]phenyl]butanoic acid | 9b6ac5db2374 | DIRECT_EXACT | SUPPORTING | true |
| EV-004 | A02-C1 | S259-W2-040 | rcsb_entry_33HA.json | struct.title | Crystal structure of human DHX8 in complex with compound 26 and ADP | c83ed87586e3 | DIRECT_EXACT | SUPPORTING | true |
| EV-005 | A02-C1 | S259-W2-031 | rcsb_33HA.cif.gz | _chem_comp loop: A1KNS non-polymer entry | A1KNS non-polymer | 777b3dbe2d3e | DIRECT_EXACT | SUPPORTING | true |
| EV-006 | A02-C1 | S259-W2-036 | rcsb_chemcomp_A1KNS.json | chem_comp.name / formula / synonyms | (2~{R})-2-[4-[3-chloranyl-4-(propan-2-ylamino)phenyl]-3-methyl-phenyl]butanoic acid | ff8b69d1007f | DIRECT_EXACT | SUPPORTING | true |
| EV-007 | A02-C2 | S259-W2-002 | acs_dhx8_landing.html | HTTP 403 response body | Just a moment... | 301dc171e5fa | NONE | ACCESS_BARRIER | false |
| EV-008 | A02-C2 | S259-W2-003 | acs_dhx8_oa.pdf | HTTP 403 response body | Just a moment... | 301dc171e5fa | NONE | ACCESS_BARRIER | false |
| EV-009 | A02-C2 | S259-W2-020 | europepmc_refetch_43146875.json | resultList.result[0] (isOpenAccess/inEPMC/inPMC/hasPDF) | "isOpenAccess":"N","inEPMC":"N","inPMC":"N" | cd3bdac51fd8 | NONE | ACCESS_BARRIER | false |
| EV-010 | A02-C2 | S259-W2-022 | openalex_dhx8_exposure.json | best_oa_location / locations (OA URLs) | pubs.acs.org/jmcmar/article-pdf | eca2565a9eef | NONE | CONTEXT_ONLY | false |
| EV-011 | A02-C3 | S259-W2-002 | acs_dhx8_landing.html | HTTP 403 response body | Just a moment... | 301dc171e5fa | NONE | ACCESS_BARRIER | false |
| EV-012 | A02-C3 | S259-W2-006 | crossref_dhx8_exposure.json | message.abstract | biaryl DHX8 inhibitors | 4177a72b8fda | INDIRECT | INSUFFICIENT | false |
| EV-013 | A02-C3 | S259-W2-020 | europepmc_refetch_43146875.json | resultList.result[0] (isOpenAccess/inEPMC/hasPDF) | "isOpenAccess":"N","inEPMC":"N","inPMC":"N" | cd3bdac51fd8 | NONE | ACCESS_BARRIER | false |
| EV-014 | A02-C4 | S259-W2-030 | rcsb_33GZ.cif.gz | _pdbx_nonpoly_scheme rows O/V/LA/XA (A1KNR on chains A-D); _pdbx_struct_assembly four monomeric author assemblies | O  6 A1KNR 1   1311 3801 A1KNR 396 A . | d09b8d325a20 | DIRECT_EXACT | CONTEXT_ONLY | false |
| EV-015 | A02-C4 | S259-W2-031 | rcsb_33HA.cif.gz | _pdbx_nonpoly_scheme rows P/AA/LA/WA (A1KNS on chains A-D); _pdbx_struct_assembly four monomeric author assemblies | P  6 A1KNS 1   1312 3801 A1KNS 282 A . | 5c5ad61f629c | DIRECT_EXACT | CONTEXT_ONLY | false |
| EV-016 | A02-C5 | S259-W2-006 | crossref_dhx8_exposure.json | message.abstract | CCT392916/MSC-2643 | 853c2b7dcb81 | INDIRECT | INSUFFICIENT | false |
| EV-017 | A02-C5 | S259-W2-002 | acs_dhx8_landing.html | HTTP 403 response body | Just a moment... | 301dc171e5fa | NONE | ACCESS_BARRIER | false |
| EV-018 | A02-C5 | S259-W2-020 | europepmc_refetch_43146875.json | resultList.result[0] (isOpenAccess/inEPMC/hasPDF) | "isOpenAccess":"N","inEPMC":"N","inPMC":"N" | cd3bdac51fd8 | NONE | ACCESS_BARRIER | false |
| EV-019 | N01-C1 | S259-W2-041 | rcsb_entry_36EO.json | struct.title | Structure of KRAS G12V bound to GNE-6226 | 1b6e5d2d3a34 | DIRECT_EXACT | SUPPORTING | true |
| EV-020 | N01-C1 | S259-W2-032 | rcsb_36EO.cif.gz | _pdbx_nonpoly_scheme chain A ligand row | K  6 A1DNN 1   210 1   A1DNN LIG A . | cef758d93e0c | DIRECT_EXACT | SUPPORTING | true |
| EV-021 | N01-C1 | S259-W2-034 | rcsb_chemcomp_A1DNN.json | chem_comp.formula / name / synonyms | C32 H32 Cl F5 N8 O2 | d4e601999d54 | DIRECT_EXACT | SUPPORTING | true |
| EV-022 | N01-C1 | S259-W2-038 | rcsb_entry_12FO.json | struct.title | Crystal structure of human KRAS G12V in complex with GMPPCP and AMG 410 | 38f82148e907 | DIRECT_EXACT | SUPPORTING | true |
| EV-023 | N01-C1 | S259-W2-029 | rcsb_12FO.cif.gz | _pdbx_nonpoly_scheme chain A GCP row | C 3 GCP   1  302 501 GCP   GCP A . | e5fd1d2dd722 | DIRECT_EXACT | SUPPORTING | true |
| EV-024 | N01-C1 | S259-W2-037 | rcsb_chemcomp_GCP.json | chem_comp.name / synonyms | 5'-Guanylylmethylenediphosphonate | a1f79a540d5e | DIRECT_EXACT | SUPPORTING | true |
| EV-025 | N01-C1 | S259-W2-033 | rcsb_chemcomp_A1DI4.json | rcsb_chem_comp_synonyms | AMG 410 | b4a58852b912 | DIRECT_EXACT | SUPPORTING | true |
| EV-026 | N01-C2 | S259-W2-004 | acs_gne6226_landing.html | HTTP 403 response body | Just a moment... | 301dc171e5fa | NONE | ACCESS_BARRIER | false |
| EV-027 | N01-C2 | S259-W2-007 | crossref_gne6226.json | message.abstract | conserved residues within the switch-II pocket while avoiding steric clashes with KRAS mutants | 8246853802ca | INDIRECT | INSUFFICIENT | false |
| EV-028 | N01-C2 | S259-W2-019 | europepmc_refetch_43125370.json | resultList.result[0] (isOpenAccess/inEPMC/hasPDF) | "isOpenAccess":"N","inEPMC":"N","inPMC":"N" | cd3bdac51fd8 | NONE | ACCESS_BARRIER | false |
| EV-029 | N01-C3 | S259-W2-001 | aacr_amg410_landing.html | HTTP 403 response body | Just a moment... | 301dc171e5fa | NONE | ACCESS_BARRIER | false |
| EV-030 | N01-C3 | S259-W2-009 | doi_amg410_resolve.html | HTTP 403 response body (redirected to AACR) | Just a moment... | 301dc171e5fa | NONE | ACCESS_BARRIER | false |
| EV-031 | N01-C3 | S259-W2-005 | crossref_amg410.json | message.abstract | AMG 410 bound to both the guanosine diphosphate (OFF) and guanosine triphosphate (ON) forms of KRAS | 632def839c31 | INDIRECT | INSUFFICIENT | false |
| EV-032 | N01-C3 | S259-W2-018 | europepmc_refetch_43109609.json | resultList.result[0] (isOpenAccess/inEPMC/hasPDF) | "isOpenAccess":"N","inEPMC":"N","inPMC":"N" | cd3bdac51fd8 | NONE | ACCESS_BARRIER | false |
| EV-033 | N01-C4 | S259-W2-004 | acs_gne6226_landing.html | HTTP 403 response body | Just a moment... | 301dc171e5fa | NONE | ACCESS_BARRIER | false |
| EV-034 | N01-C4 | S259-W2-001 | aacr_amg410_landing.html | HTTP 403 response body | Just a moment... | 301dc171e5fa | NONE | ACCESS_BARRIER | false |
| EV-035 | N01-C4 | S259-W2-007 | crossref_gne6226.json | message.abstract | switch-II pocket | 8705443b31c5 | INDIRECT | INSUFFICIENT | false |
| EV-036 | N01-C4 | S259-W2-005 | crossref_amg410.json | message.abstract | guanosine triphosphate (ON) forms of KRAS | 05360425e482 | INDIRECT | INSUFFICIENT | false |
| EV-037 | N01-C5 | S259-W2-032 | rcsb_36EO.cif.gz | _pdbx_nonpoly_scheme chain A ligand row (A1DNN) | K  6 A1DNN 1   210 1   A1DNN LIG A . | cef758d93e0c | DIRECT_EXACT | SUPPORTING | true |
| EV-038 | N01-C5 | S259-W2-032 | rcsb_36EO.cif.gz | _pdbx_nonpoly_scheme chain A ligand row (GDP) | I  4 GDP   1   208 257 GDP   GDP A . | 835dbd4d4bcc | DIRECT_EXACT | SUPPORTING | true |
| EV-039 | N01-C5 | S259-W2-032 | rcsb_36EO.cif.gz | _pdbx_nonpoly_scheme chain A ligand row (MG) | J  5 MG    1   209 258 MG    MG  A . | 3cb3fbefac20 | DIRECT_EXACT | SUPPORTING | true |
| EV-040 | N01-C5 | S259-W2-029 | rcsb_12FO.cif.gz | _pdbx_nonpoly_scheme chain A ligand row (GCP) | C 3 GCP   1  302 501 GCP   GCP A . | e5fd1d2dd722 | DIRECT_EXACT | SUPPORTING | true |
| EV-041 | N01-C5 | S259-W2-029 | rcsb_12FO.cif.gz | _pdbx_nonpoly_scheme chain A ligand row (A1DI4) | D 4 A1DI4 1  303 701 A1DI4 UNL A . | 4fb708587b19 | DIRECT_EXACT | SUPPORTING | true |
| EV-042 | N01-C5 | S259-W2-029 | rcsb_12FO.cif.gz | _pdbx_nonpoly_scheme chain A ligand row (SO4) | E 5 SO4   1  304 1   SO4   SO4 A . | bb7f6f2fc226 | DIRECT_EXACT | SUPPORTING | true |
| EV-043 | N01-C5 | S259-W2-029 | rcsb_12FO.cif.gz | _pdbx_nonpoly_scheme chain A ligand row (MG) | B 2 MG    1  301 301 MG    MG  A . | 32faa9c29284 | DIRECT_EXACT | SUPPORTING | true |
| EV-044 | N01-C5 | S259-W2-033 | rcsb_chemcomp_A1DI4.json | rcsb_chem_comp_synonyms | AMG 410 | b4a58852b912 | DIRECT_EXACT | SUPPORTING | true |
| EV-045 | N01-C6 | S259-W2-007 | crossref_gne6226.json | message.abstract | GNE-6226, a pan-KRAS inhibitor | e8033a527f9b | DIRECT_EXACT | SUPPORTING | false |
| EV-046 | N01-C6 | S259-W2-005 | crossref_amg410.json | message.abstract | AMG 410, an orally bioavailable, reversible pan-KRAS inhibitor | 59171ac46e53 | DIRECT_EXACT | SUPPORTING | false |
| EV-047 | N01-C6 | S259-W2-005 | crossref_amg410.json | message.abstract | guanosine diphosphate (OFF) and guanosine triphosphate (ON) forms of KRAS | 6d42e68aa1ca | DIRECT_EXACT | SUPPORTING | false |

## 5. 한계와 미해결 사유

- HTTP 403 Cloudflare challenge pages for ACS DHX8 landing/OA PDF, ACS GNE-6226, AACR AMG 410 landing and DOI resolver; saved verbatim and not bypassed.
- Europe PMC core records for PMIDs 43146875/43125370/43109609 report isOpenAccess=N, inEPMC=N, hasPDF=N and subscription required; no PMCID/full text exposed.
- OpenAlex search endpoints for target queries returned HTTP 503 JSON service errors; no results retrieved.
- OpenAlex and Semantic Scholar show DHX8 OA only at the ACS PDF URL (HTTP 403 here); GNE-6226 and AMG 410 records are closed with no repository full text.
- PubMed EFetch XML contains abstracts/metadata only; publisher-deposited Crossref abstracts are abstract-only and cannot support decisive claims.
- Companion PMC13492272 full text (earlier DHX8 series) was accessible but contains no occurrences of 33GZ/33HA/A1KNR/A1KNS/compound 15/compound 26; indirect background only.
- Official PDB snapshots contain no _struct_site annotations for 33GZ/33HA/36EO/12FO; absence of a site annotation is not proof of ambiguity or non-overlap.
- W3 사전 기하 출력, 자체 좌표 재계산, 기존 라벨/선정 근거는 외부 진실의 증거로 사용하지 않았다. 동결 라벨/분모/패널은 변경하지 않았다.

## 6. 검증과 재현

```bash
python3 benchmarks/docking_search_v2/step11_stage2_5_9_w2_external_expected_label_audit.py build
python3 benchmarks/docking_search_v2/step11_stage2_5_9_w2_external_expected_label_audit.py verify --check-sources
python3 -m pytest -q tests/unit/test_step11_stage2_5_9_w2_external_expected_label_audit.py
```

- 빌드는 동결 프로토콜·M56 파일 해시, 8쌍/88위치, 11주장/7결정적 주장을 검증하고 동일 바이트를 재생성한다. `sha256_manifest.json`은 자기 자신을 제외한 프로토콜/결과 파일 해시를 기록한다.
- `--check-sources`는 로컬 캐시 스냅샷 46개의 바이트/해시와 모든 excerpt의 정규화 문자열 일치를 검사한다(네트워크 미사용; 캐시 없으면 실패 폐쇄).

## 7. 권고

- 동결 기대 라벨 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`(M56_A02), `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`(M56_N01)과 8쌍/88위치 분모를 변경하지 말 것.
- 결정적 결론에는 합법적 접근 가능한 원 논문 전문 또는 저자/공식 사이트 주석이 필요하다. 현재 공개 접근만으로는 두 쌍 모두 `INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN`으로 남긴다.
