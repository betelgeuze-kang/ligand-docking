# Stage 2.5.4 W1 P1-01 — 원문·입체화학 검증 및 대체 자료 감사

- schema: `betelgeuze.stage11_stage2_5_4_w1_p1_source_verification/1.0.0`
- branch/base: `codex/step11-s25-w1-g4` / `00dd7e456321b926a706f151275629b5452aa95c`
- generated_at_utc: `2026-12-27T23:06:12Z`
- audit_status: **READY_FOR_CENTRAL_REVIEW**; G4: **BLOCKED**; G6: **BLOCKED**
- frozen official_K=101; Tier-A independent_eval baseline: Ki 2/200, Kd 0/200; new formal eval increment = 0; all claim flags false; locked_v1 absent.

## 결론 요약

- P0 두 행: Both BindingDB rows 410527 and 410529 have a source-key stereochemistry CONFLICT: provided InChIKeys lack stereo (UHFFFAOYSA-N) while raw CXSMILES |r| parsed by RDKit and independent CCD ideal/3D/PubChem layers specify S (LURJTMIESA-N / ZETCQYMHSA-N). Fail closed: CONFLICT/dev-only, no promotion, formal eval increment 0.
- 대체 자료: 12 existing sources reviewed and enriched; public author-manuscript/repository/supplement routes checked; no new eligible source under frozen whitelist. ChEMBL 15 groups remain flagged/license-rejected; recovered 2 rows remain dev-only; official counts remain Ki 2/200 and Kd 0/200 (shortfalls 198 and 200), G4 BLOCKED.
- IC50 대체 없음, 허용 목록 변경 없음, 공식 평가 분모/기존 2/200 유지.
- 2012 논문 원문: not retrieved; publisher 403 and no repository copy; 410527 label (1d/(8)) UNKNOWN; 410529 2a/L-257 MATCH via abstract+patent.

## 두 행 대조표 (P0/P1)

| row | DOI/PMID | Ki (nM) | 제공 InChIKey | raw CXSMILES flag | RDKit InChIKey | 반대 입체 | 미지정 | CCD/좌표/PubChem | 판정 | 라벨 |
|---|---|---|---|---|---|---|---|---|---|---|
| 410527 | 10.3109/14756366.2011.573480 / 21740101 | 145000 | ZYIBCZWVLDODOL-UHFFFAOYSA-N | \|r\| | ZYIBCZWVLDODOL-LURJTMIESA-N | ZYIBCZWVLDODOL-ZCFIWIBFSA-N | ZYIBCZWVLDODOL-UHFFFAOYSA-N | ZYIBCZWVLDODOL-LURJTMIESA-N/ZYIBCZWVLDODOL-LURJTMIESA-N/ZYIBCZWVLDODOL-LURJTMIESA-N | **CONFLICT** | 1d; (8) (UNKNOWN) |
| 410529 | 10.3109/14756366.2011.573480 / 21740101 | 13000 | XMBSMMCPKFDGEO-UHFFFAOYSA-N | \|r\| | XMBSMMCPKFDGEO-ZETCQYMHSA-N | XMBSMMCPKFDGEO-SSDOTTSWSA-N | XMBSMMCPKFDGEO-UHFFFAOYSA-N | XMBSMMCPKFDGEO-ZETCQYMHSA-N/XMBSMMCPKFDGEO-ZETCQYMHSA-N/XMBSMMCPKFDGEO-ZETCQYMHSA-N | **CONFLICT** | 2a; L-257 (MATCH) |

### 행별 세부

### Row 410527 — `BDB:410527:Ki`
- 원본: BindingDB archive `35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c`, line 410528, row SHA-256 `669b1ec63b22832ebb4744dc40205dd100ce969ddd7cc9161b40dffb3418dc23`; target `N(G),N(G)-dimethylarginine dimethylaminohydrolase 1` (O94760), sequence len 285.
- 식별자: DOI `10.3109/14756366.2011.573480`, PMID `21740101`, AID `aid1803038`, CID 44593548, SID 252826949, monomer 152699.
- 친화도: Ki ` 1.45e+5` nM (= `145` µM), relation `=`, pH 7.4000, temp 37.00 C; IC50 미사용.
- 라벨: raw `(S)-2-Amino-5-propionimidamidopentanoic acid (8)::hDDAH inhibitor, 1d`; 상태 **UNKNOWN** — Row label (8) and 1d appear in BindingDB raw row and PubChem synonym, but accessible 2012 article full text is unavailable and 2009/patent numbering does not establish 2012 1d; do not promote on abstract alone.
- 스테레오 레이어: provided `ZYIBCZWVLDODOL-UHFFFAOYSA-N` (InChI `/t` layer: False); raw `CCC(=N)NCCC[C@H](N)C(O)=O \|r\|` + CXSMILES `|r|`; RDKit `ZYIBCZWVLDODOL-LURJTMIESA-N` (CIP [{'atom_index': 8, 'cip': 'S'}]); CCD `ZYIBCZWVLDODOL-LURJTMIESA-N`; PDB `3I4A` 2 copy(ies) `ZYIBCZWVLDODOL-LURJTMIESA-N`; PubChem `ZYIBCZWVLDODOL-LURJTMIESA-N`.
- 연결성/입체 비교: {"provided_connectivity_block": "ZYIBCZWVLDODOL", "rdkit_connectivity_block": "ZYIBCZWVLDODOL"}; connectivity_conflict=False, stereo_conflict=True.
- 반대 입체 counterexample `ZYIBCZWVLDODOL-ZCFIWIBFSA-N`, 미지정 `ZYIBCZWVLDODOL-UHFFFAOYSA-N`; agreement: `{"provided_vs_rdkit": "CONFLICT", "provided_vs_ccd": "CONFLICT", "provided_vs_coordinate": "CONFLICT", "provided_vs_pubchem": "CONFLICT", "rdkit_vs_ccd": "MATCH", "rdkit_vs_coordinate": "MATCH", "rdkit_vs_pubchem": "MATCH", "rdkit_vs_pubchem_aid": "MATCH"}`
- 판정 **CONFLICT** (reasons: provided_key_differs_from_raw_smiles_rdkit_key, raw_cxsmiles_has_relative_stereo_flag__r__while_rdkit_interprets_absolute_chirality); disposition `DEV_ONLY_NOT_PROMOTED`; official eval increment 0; No baseline Tier-A count change: Ki 2/200, Kd 0/200; BLOCKED.
- PDB citation: `{'title': 'Developing dual and specific inhibitors of dimethylarginine dimethylaminohydrolase-1 and nitric oxide synthase: toward a targeted polypharmacology to control nitric oxide.', 'journal_abbrev': 'Biochemistry', 'year': '2009', 'doi': '10.1021/bi9007098', 'pmid': '19663506'}`; CCD comp `LN5` ("N5-(1-iminopropyl)-L-ornithine", "C8 H17 N3 O2", heavy 13).
- PDB active-site contacts (≤5 Å union): 39 residues — `A:ALA29, A:ARG145, A:ARG98, A:ASP127, A:ASP130, A:ASP269, A:ASP73, A:ASP79, A:CYS274, A:GLU78, A:GLY129, A:GLY270, A:HIS173, A:LEU271, A:LEU30, A:LYS175, A:PHE76, A:SER176, A:THR273, A:VAL268, B:ARG145, B:ARG98, B:ASP127, B:ASP130, B:ASP269, B:ASP73, B:ASP79, B:CYS274, B:GLU78, B:GLY129, B:GLY270, B:HIS173, B:LEU271, B:LEU30, B:LYS175, B:PHE76, B:SER176, B:THR273, B:VAL268`.
- Citation checks: `{"pdb_cif_citation": {"title": "Developing dual and specific inhibitors of dimethylarginine dimethylaminohydrolase-1 and nitric oxide synthase: toward a targeted polypharmacology to control nitric oxide.", "journal_abbrev": "Biochemistry", "year": "2009", "doi": "10.1021/bi9007098", "pmid": "19663506"}, "expected_doi": "10.1021/bi9007098", "expected_pmid": "19663506", "pdb_citation_doi_matches": true, "pdb_citation_pmid_matches": true, "pdb_citation_year": "2009", "pdb_citation_journal": "Biochemistry", "pdb_citation_title": "Developing dual and specific inhibitors of dimethylarginine dimethylaminohydrolase-1 and nitric oxide synthase: toward a targeted polypharmacology to control nitric oxide."}`.

### Row 410529 — `BDB:410529:Ki`
- 원본: BindingDB archive `35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c`, line 410530, row SHA-256 `a46d15a535abdebd757d0ea7d1ea43270e7ce1e12839a71b1bffd05766b79e2b`; target `N(G),N(G)-dimethylarginine dimethylaminohydrolase 1` (O94760), sequence len 285.
- 식별자: DOI `10.3109/14756366.2011.573480`, PMID `21740101`, AID `aid1803038`, CID 11413609, SID 251911201, monomer 141899.
- 친화도: Ki ` 1.3e+4` nM (= `13` µM), relation `=`, pH 7.4000, temp 37.00 C; IC50 미사용.
- 라벨: raw `hDDAH inhibitor, 2a::US8921421, L-257`; 상태 **MATCH** — Accessible 2012 abstract explicitly identifies 2a = N(ω)-(2-methoxyethyl)-L-arginine (L-257); PubChem/patent synonyms and patent table L-257 (Ki 13±2 µM) corroborate.
- 스테레오 레이어: provided `XMBSMMCPKFDGEO-UHFFFAOYSA-N` (InChI `/t` layer: False); raw `COCCNC(=N)NCCC[C@H](N)C(O)=O \|r\|` + CXSMILES `|r|`; RDKit `XMBSMMCPKFDGEO-ZETCQYMHSA-N` (CIP [{'atom_index': 11, 'cip': 'S'}]); CCD `XMBSMMCPKFDGEO-ZETCQYMHSA-N`; PDB `2JAJ` 2 copy(ies) `XMBSMMCPKFDGEO-ZETCQYMHSA-N`; PubChem `XMBSMMCPKFDGEO-ZETCQYMHSA-N`.
- 연결성/입체 비교: {"provided_connectivity_block": "XMBSMMCPKFDGEO", "rdkit_connectivity_block": "XMBSMMCPKFDGEO"}; connectivity_conflict=False, stereo_conflict=True.
- 반대 입체 counterexample `XMBSMMCPKFDGEO-SSDOTTSWSA-N`, 미지정 `XMBSMMCPKFDGEO-UHFFFAOYSA-N`; agreement: `{"provided_vs_rdkit": "CONFLICT", "provided_vs_ccd": "CONFLICT", "provided_vs_coordinate": "CONFLICT", "provided_vs_pubchem": "CONFLICT", "rdkit_vs_ccd": "MATCH", "rdkit_vs_coordinate": "MATCH", "rdkit_vs_pubchem": "MATCH", "rdkit_vs_pubchem_aid": "MATCH"}`
- 판정 **CONFLICT** (reasons: provided_key_differs_from_raw_smiles_rdkit_key, raw_cxsmiles_has_relative_stereo_flag__r__while_rdkit_interprets_absolute_chirality); disposition `DEV_ONLY_NOT_PROMOTED`; official eval increment 0; No baseline Tier-A count change: Ki 2/200, Kd 0/200; BLOCKED.
- PDB citation: `{'title': 'Disruption of methylarginine metabolism impairs vascular homeostasis.', 'journal_abbrev': 'Nat. Med.', 'year': '2007', 'doi': '10.1038/nm1543', 'pmid': '17273169'}`; CCD comp `D20` ("N~5~-{IMINO[(2-METHOXYETHYL)AMINO]METHYL}-L-ORNITHINE", "C9 H20 N4 O3", heavy 16).
- PDB active-site contacts (≤5 Å union): 40 residues — `A:ALA28, A:ARG144, A:ARG30, A:ARG97, A:ASN220, A:ASP126, A:ASP268, A:ASP72, A:ASP78, A:CYS273, A:GLU77, A:GLY128, A:GLY269, A:HIS172, A:LEU270, A:LEU29, A:LYS174, A:PHE75, A:SER175, A:THR272, A:VAL267, B:ALA28, B:ARG30, B:ARG97, B:ASN220, B:ASP268, B:ASP72, B:ASP78, B:CYS273, B:GLU77, B:GLY128, B:GLY269, B:HIS172, B:LEU270, B:LEU29, B:LYS174, B:PHE75, B:SER175, B:THR272, B:VAL267`.
- Citation checks: `{"pdb_cif_citation": {"title": "Disruption of methylarginine metabolism impairs vascular homeostasis.", "journal_abbrev": "Nat. Med.", "year": "2007", "doi": "10.1038/nm1543", "pmid": "17273169"}, "expected_doi": "10.1038/nm1543", "expected_pmid": "17273169", "pdb_citation_doi_matches": true, "pdb_citation_pmid_matches": true, "pdb_citation_year": "2007", "pdb_citation_journal": "Nat. Med.", "pdb_citation_title": "Disruption of methylarginine metabolism impairs vascular homeostasis."}`.

## 반증 가능한 판정 정의와 반례

- MATCH: 모든 필수 레이어가 동일하고 `|r|` 상대 입체 모호성이 없으며 라벨 MATCH. CONFLICT: 어느 필수 레이어라도 불일치하거나, 상대 입체 플래그가 절대 입체 키와 충돌. UNKNOWN: 필수 레이어 누락/파싱 실패 또는 라벨 미확정. MATCH가 아니면 승격하지 않는다.

| case | expected | actual | pass | reason |
|---|---|---|---|---|
| synthetic_match_all_layers_s | MATCH | MATCH | True |  |
| row_like_conflict_omitted_stereo | CONFLICT | CONFLICT | True | provided_key_differs_from_raw_smiles_rdkit_key; raw_cxsmiles_has_relative_stereo_flag__r__while_rdkit_interprets_absolute_chirality |
| opposite_enantiomer_conflict | CONFLICT | CONFLICT | True | provided_key_differs_from_raw_smiles_rdkit_key |
| relative_stereo_flag_conflict | CONFLICT | CONFLICT | True | raw_cxsmiles_has_relative_stereo_flag__r__while_rdkit_interprets_absolute_chirality |
| connectivity_mismatch_conflict | CONFLICT | CONFLICT | True | provided_key_differs_from_raw_smiles_rdkit_key |
| missing_3d_evidence_unknown | UNKNOWN | UNKNOWN | True | cif_coordinate_ligand_copy; missing_required_evidence |
| unparseable_smiles_unknown | UNKNOWN | UNKNOWN | True | missing_required_evidence; rdkit_parse_failed |
| label_unconfirmed_but_structure_match_unknown | UNKNOWN | UNKNOWN | True | structure_layers_agree_but_label_status_UNKNOWN |

## 문헌·접근 근거

- 2009 오픈액세스 원문(PMC2746464): L-IPO를 13, L-257을 16으로 번호; L-IPO Ki 52±4 µM; 3I4A 구조; 145 µM 친화도 없음; compound 8은 L-IPO와 다른 화합물.
- 2012 요약(PubMed 21740101): 2a = N(ω)-(2-methoxyethyl)-L-arginine (L-257) 명시. 전문/표는 접근 불가(출판사 403), 1d/(8) 번호는 2012 원문 없이 단정하지 않음.
- 2024 리뷰(PMC10958460): L-257 (13) Ki 13 µM, L-IPO (59) Ki 52 µM; 2016 리뷰(PMC6273216): L-257 IC50 22 µM; 둘 다 145 µM 없음.
- 미국특허 US8921421 표: L-257 inhibition 89±2%, IC50 29±7 µM, Ki 13±2 µM; L-257 텍스트 확인; 1d/145 µM 없음.
- 2012 저널 참조: {"doi": "10.3109/14756366.2011.573480", "pmid": "21740101", "journal": "J Enzyme Inhib Med Chem", "year": "2012", "volume": "27", "issue": "1", "pages": "24-28"}
- 공개 저자 원고/기관 저장소/보충자료 조사: 출판사 PDF 403(우회 없음), Unpaywall bronze·비오픈 라이선스, OpenAlex/Semantic Scholar 저장소 PDF 없음, CAUPub 봇 차단, MACAU OAI 404, DNB SRU 468건 중 무관, CORE 429, Figshare 404, DataCite/Zenodo/Dryad 0건, Google Scholar CAPTCHA, ResearchGate 403. 어떤 접근제어 우회도 수행하지 않음.
- PubChem CID 44593548/11413609, SID 252826949/251911201, AID 1803038은 모두 동일 S 입체키와 Ki 145000/13000 nM를 미러링하나 BindingDB 파생이며 독립 실험 증거가 아님.

### 주장별 근거 위치·화합물 번호·입체형·측정값 원장

#### C1 — VERIFIED_PARTIAL (historical numbering differs from 2012)
- 주장: L-IPO Ki 52±4 µM (also 50±4 µM in text); no 145 µM value.
- 화합물 번호: L-IPO (13); L-257 (16)
- 입체형 근거: L-IPO and L-257 names in 2009 open-access article; 3I4A coordinates corroborate L-IPO S (CCD LN5).
- 근거 위치: PMC2746464 XML: snippets for 'L-IPO (13)', 'L-257 (16)', '52 ± 4', '3I4A', '145'; exact quotes in literature_evidence.paper2009_open_access.
  - `pmc2746464_ncbi_xml`: URL `https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=2746464&retmode=xml`, 확인일 `2026-12-28`, 상태 `200 via NCBI E-utilities; cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/PMC2746464_ncbi.xml`, sha256 `fbecc62adedbdf0e7b740b11269ceb119b6eb0b6a0894e97939b6db5839cff03`

#### C2 — ABSTRACT_ONLY; 1d/(8) assignment UNKNOWN
- 주장: No 145 µM or 13 µM value in accessible abstract; article metadata verified only.
- 화합물 번호: 2a
- 입체형 근거: Abstract names 2a as N(ω)-(2-methoxyethyl)-L-arginine (L-257); no full-text stereochemical table accessible.
- 근거 위치: PubMed 21740101 summary JSON; CrossRef DOI 10.3109/14756366.2011.573480; Europe PMC reference pages 24-28 (2012, vol 27 issue 1).
  - `pubmed_21740101_summary`: URL `https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&id=21740101&retmode=json`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubmed_summary.json`, sha256 `097cdfb1e8cceade87b44001a26798bc202172d6d1cde8028b6b3c1b396c0e5a`
  - `crossref_doi`: URL `https://api.crossref.org/works/10.3109/14756366.2011.573480`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/crossref_doi.json`, sha256 `0eb256571c7781d122ac438bca20ac75b208686ed58369a3c11bd987a4b24384`
  - `europepmc_search`: URL `https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:10.3109/14756366.2011.573480&format=json`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/europepmc_search.json`, sha256 `eb442578e18a2d498e67ab50f5a059372d448c02fd2c59daec4ea9f2a8bbee38`

#### C3 — SECONDARY_CORROBORATION
- 주장: L-257 Ki 13 µM; L-IPO Ki 52 µM (review table text).
- 화합물 번호: L-257 (13); L-IPO (59)
- 입체형 근거: Review names both L-amino-acid inhibitors; secondary.
- 근거 위치: PMC10958460 XML snippet at 'L-257'/'L-IPO' table row.
  - `pmc10958460_review`: URL `https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=10958460&retmode=xml`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/PMC10958460.xml`, sha256 `e6d11a20a3bd927a5a1068a7db284feea77c483ba09220d769c77655ea3ec6f6`

#### C4 — SECONDARY_CORROBORATION; IC50 NOT SUBSTITUTED
- 주장: L-257 IC50 22 µM; IC50 only, not used as G4 Ki/Kd.
- 화합물 번호: L-257 (compound 39)
- 입체형 근거: Review names Nω-(2-methoxyethyl)-L-arginine; secondary.
- 근거 위치: PMC6273216 XML snippet at 'L-257' Scheme 9 text.
  - `pmc6273216_review`: URL `https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=6273216&retmode=xml`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/PMC6273216.xml`, sha256 `456f3a4ca08de2fa551a6dd0eda437c8a6467faa20ffb5e9f8f56504ef0b1362`

#### C5 — VERIFIED_TABLE; secondary corroboration
- 주장: Table 1: inhibition 89±2%, IC50 29±7 µM, Ki 13±2 µM; no 145 µM or 1d row found.
- 화합물 번호: L-257
- 입체형 근거: Patent table/text identifies L-257; not a stereochemical proof.
- 근거 위치: US8921421 Table 1 row 'L-257' in cached HTML; snippet saved in literature_evidence.patent.l257_table_snippet.
  - `patent_us8921421_html`: URL `https://patents.google.com/patent/US8921421B2/en`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/patent_US8921421.html`, sha256 `e0f4d024cf60439623831dd2beab9b0176844c088892610ece476a6a99f24eb6`
  - `patent_us8921421_pdf`: URL `https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/8921421`, 확인일 `2026-12-28`, 상태 `200 cached; PDF is image-only (pdftotext returns 9 chars)`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/uspto_patent_US8921421.pdf`, sha256 `b702e5142839106fbf094318ca1fbbde016626b037ff1326d0ee3e4e315b056a`

#### C6 — MIRROR_ONLY
- 주장: AID CSV mirrors Ki 145000 and 13000 nM.
- 화합물 번호: CID 44593548 / 11413609; SID 252826949 / 251911201; AID 1803038
- 입체형 근거: CID/SID/AID mirror S isomeric keys LURJTMIESA-N / ZETCQYMHSA-N; PubChem is BindingDB-derived mirror, not independent experiment.
- 근거 위치: PubChem PUG REST cached JSON/CSV; SID synonyms include BDBM152699/BDBM141899 and US8921421 L-257; row details cite exact files.
  - `pubchem_cid_44593548_props`: URL `https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/44593548/property/Title,MolecularFormula,InChI,InChIKey,SMILES,CanonicalSMILES,IsomericSMILES,ConnectivitySMILES/JSON`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_props_44593548_2d.json`, sha256 `b616054577fbfd5b2a907de98cf2ed96bd29adbf4eba607ac2b0518ed0ddf9fd`
  - `pubchem_cid_11413609_props`: URL `https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/11413609/property/Title,MolecularFormula,InChI,InChIKey,SMILES,CanonicalSMILES,IsomericSMILES,ConnectivitySMILES/JSON`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_props_11413609_2d.json`, sha256 `92743d978746e85fc273380b54c93c23ad16bb6eaaf32703e7380ee0ebae0255`
  - `pubchem_sid_252826949`: URL `https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance/sid/252826949/JSON`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_sid_252826949.json`, sha256 `1c390d41baed0975dfd4f71caf3f31c368caad3af07a69ad5f59df6de291879a`
  - `pubchem_sid_251911201`: URL `https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance/sid/251911201/JSON`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_sid_251911201.json`, sha256 `c8bf8155938cbe3cbc5d66b69e95aaf99f1c20f26f2e90007ef4cc3eb14a3596`
  - `pubchem_aid1803038_csv`: URL `https://pubchem.ncbi.nlm.nih.gov/rest/pug/assay/aid/1803038/CSV`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_aid1803038_csv.csv`, sha256 `cc7ed46c73c445f6d5619995eed267b54235363c807870e8d5a6522a23144631`
  - `pubchem_aid1803038_summary`: URL `https://pubchem.ncbi.nlm.nih.gov/rest/pug/assay/aid/1803038/summary/JSON`, 확인일 `2026-12-28`, 상태 `200 cached`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_aid_1803038_summary.json`, sha256 `4d44fa490676397814dee0a6747298196f8871de7c0e94c70a5b1677e91a2f58`
  - `pubchem_synonyms`: URL `https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/44593548/synonyms/JSON; second file for CID 11413609`, 확인일 `2026-12-28`, 상태 `200 cached (two files)`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_synonyms_44593548.json`, sha256 `ab0ff443f15ef5230dca78c35d44158612f28b4995013c5e731582a2cc275267`
  - `pubchem_view_pages`: URL `https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/data/compound/11413609/JSON`, 확인일 `2026-12-28`, 상태 `200 cached (CID 44593548 and 11413609)`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_view_cid11413609.json`, sha256 `a9acf3f8a171fb57f27dc0578a394e84dc22a1b97a1b307a8179af2d04e3759d`
  - `pubchem_xrefs`: URL `https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/11413609/xrefs/PatentID/TXT; 44593548 empty; PubMed xrefs separately`, 확인일 `2026-12-28`, 상태 `200 cached (4 files)`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_xref_patent_11413609.txt`, sha256 `b158497018433be6d4cb6ae7d1105661811489b7e2e7285a47f15ad462f183d5`

#### C7 — PRIMARY_RAW_ROW_CONFLICT; DEV_ONLY
- 주장: Ki 145000 nM (410527) and 13000 nM (410529), pH 7.4, 37 C, relation '=', nM units, PMID 21740101 / DOI 10.3109/14756366.2011.573480.
- 화합물 번호: 410527 raw label 1d/(8); 410529 raw label 2a/L-257
- 입체형 근거: Raw CXSMILES has `|r|`; provided keys omit stereo; RDKit/CCD/3D/PubChem infer S; row verdict CONFLICT fail-closed.
- 근거 위치: BindingDB TSV lines 410528 and 410530; row SHA-256 in primary_rows; archive SHA-256 35d5d09c...; RCSB 3I4A/2JAJ coordinates and citations separately.
  - `bindingdb_raw_archive`: URL `https://www.bindingdb.org/rwd/bind/chemsearch/marvin/MDownloadOptions.jsp?Filter=C&DownloadAll=1`, 확인일 `2026-12-28`, 상태 `cached earlier; SHA-256 verified locally`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/BindingDB_All_202612_tsv.zip`, sha256 `35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c`

#### C8 — ACCESS_FAILED; UNKNOWN
- 주장: 145 µM value not independently confirmed in accessible primary full text; no access-control bypass attempted.
- 화합물 번호: 2012 paper 1d/(8)
- 입체형 근거: Full text/table unavailable; cannot verify 2012 1d/(8) assignment beyond raw BindingDB label/PubChem synonym.
- 근거 위치: Publisher PDF attempt returned HTTP 403 Cloudflare challenge; BindingDB monomer page returned HTTP 404; no author manuscript/repository copy.
  - `paper2012_landmark_pdf_attempt`: URL `https://www.tandfonline.com/doi/pdf/10.3109/14756366.2011.573480`, 확인일 `2026-12-28`, 상태 `HTTP 403 Cloudflare challenge in session; no full text saved`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/paper2012_landmark_pdf.attempt.txt`, sha256 `ef8d376f2d327820ebe6e5e65908b65e745a07061a1b219fa8eb0ba8cfd3cde4`
  - `bindingdb_monomer_page_141899_html`: URL `https://www.bindingdb.org/rwd/bind/chemsearch/marvin/MolStructure.jsp?monomerid=141899`, 확인일 `2026-12-28`, 상태 `HTTP 404 error page cached; not a positive source`, path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/bindingdb_monomer_141899.html`, sha256 `64b302e49f2a7be6a5967e0ce04f00706829d8e3d72c71c8ade876adb1b34eb7`


## 대체 자료 출처 비교

| source_id | whitelist | decision | license/terms | URL / access | version | observed denominator | observed funnel | expected yield | commercial | cost/effort | risk | recommendation | stage254 verdict / limits |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BindingDB_direct | ALLOWED (BindingDB_direct) | keep_only_after_source_invariant_qualification; 2 new rows are dev, not formal eval | Curated direct records: CC BY 4.0; page notes imported ChEMBL data CC BY-SA 3.0 | https://www.bindingdb.org/rwd/bind/info.jsp / info page 200 cached; raw archive cached and hash-verified | BindingDB_All_202612 TSV zip (SHA256 35d5...); curated direct CC-BY subset | 93,088 direct rows; 9,999 Tier-A numeric rows; 9,967 RDKit-valid; 568 strict rows; 381 kept groups; 6 clean | 93,088 direct rows -> 9,999 Tier-A numeric -> 9,967 RDKit-valid -> 568 strict-3D rows/565 PDBs -> 381 kept groups -> 6 clean (4 baseline overlap + 2 new) | 현 동결 split에서 공식 eval 증가 0; 회수 2건은 source-invariant 미확인/dev(최상한 가정 Ki 4/200, 그래도 196 부족) | allowed_for_direct_CC_BY_4.0 | 자료 확보 비용 없음(이미 보유·검증); 원 논문 1d/2a 명칭 확인에는 기관/출판사 접근 비용 | 원 논문·source invariant 미확인, dev split 고정, 200건 규모와 무관 | whitelist 유지; 2건은 공식 승격 금지(prospective protocol/논문 확인 전 dev); 200건 전략은 별도 필요 | CONFLICT for both rows; retained DEV ONLY; official eval delta 0 / Raw TSV rows 410527/410529 and archive SHA-256 verified; both provided InChIKeys stripped stereo whereas raw CXSMILES \|r\|/RDKit and independent CCD/3D/PubChem layers are S; 410527 1d label unconfirmed in accessible 2012 article text; 410529 2a/L-257 confirmed by abstract/patent. / Publisher full text 403; no author manuscript/repository copy; BindingDB monomer page 404; supplementary table not found. |
| RCSB_PDB | ALLOWED_STRUCTURE_ONLY (RCSB_PDB) | keep_as_3D_evidence_only | CC0 1.0 | https://www.rcsb.org/ / local cache; CIF/CCD hashes verified | PDB/CCD snapshot caches; components.cif.gz SHA256 25d21514...; 565 CIFs | 565 candidate PDBs; 581 synthetic records; 553 valid / 28 invalid; 548 valid rows; 540 PDBs; 329 IKs | 565 candidate PDBs / 581 synthetic records / 553 valid records / 548 rows / 540 PDBs / 329 IKs | 친화도 0건(구조·3D 증거 전용); 기존 565 PDB 후보 검증에 기여 | allowed | 저비용(CC0, 기존 cache 재사용) | 매우 낮음(CC0)이나 친화도 수치 부재 | 구조 증거로만 유지; affinity source로 확장 금지 | Structure-only corroboration PASS (not affinity source) / 3I4A two LN5 copies (chains A/B) and 2JAJ one D20 copy yield S isomeric InChIKeys from coordinates; CCD LN5/D20 ideal coordinates agree. / 3D coordinates confirm S but cannot verify 1d/(8) isotope/label numbering. |
| ChEMBL_37 | REJECTED_BY_FROZEN_WHITELIST (ChEMBL is not allowed) | do_not_use_under_frozen_contract; no owner-approved promotion | CC BY-SA 3.0 Unported (ChEMBL about page cached); EBI Terms of Use | https://www.ebi.ac.uk/chembl/ / API 200 / cached; license page cached | ChEMBL_37 (release 2026-05-01); cached API snapshot | 2,064 activities; 48 B assays; 406 Kd strict numeric; 37 strict valid records; 18 groups; 15 kept; 3 conflicts; 0 clean | 2,064 activities / 48 assays / 207 IKs / 7 targets / 1 document -> 406 Kd strict numeric (Ki=0, IC50=660 excluded) -> 37 strict-3D records / 18 PDBs / 18 IKs -> 18 groups -> 15 kept / 3 conflicts -> 0 clean / 15 binding-site flagged | 라이선스 예외 시에도 clean 0(15/15 binding-site flagged); 적격 증가 0 | allowed_with_sharealike_attribution_conditions | 추가 비용 없음(기수집); 재검증해도 실익 없음 | CC BY-SA 3.0 copyleft/whitelist 위반 + binding-site 누출 | DO_NOT_ADOPT; 종료 | No new eligible groups; outside frozen whitelist / Unchanged prior audit: 2,064 activities ->406 Kd ->37 valid ->15 groups, all 15 have binding-site identity >=0.40; license CC BY-SA 3.0 rejected. New LIT-PCBA scan of all 15 retained ligand keys (1,565,523 ligands, 20 files, 10 targets) found 0 exact canonical SMILES and 0 Tanimoto>=0.85 hits (max 0.7727); leakage flags still block the groups. / CC BY-SA 3.0 share-alike incompatible with frozen whitelist. |
| LIT-PCBA | NOT_AN_AFFINITY_SOURCE; used only as leakage reference in frozen audit | leakage_only_no_promotion | Public academic benchmark cache; no explicit commercial license confirmed in this run | https://github.com/HY-Lee-Lab/LIT-PCBA / local cache from prior frozen audit; no new license fetch | Frozen local LIT-PCBA cache; 10 targets / 20 files | 10 targets, 20 files, 1,565,523 ligands; recovered scan 320 IKs -> 482 exact/643 Tanimoto; ChEMBL scan 15 IKs -> 0/0 | 10 targets, 20 files, 1,565,523 ligands; recovered BindingDB scan 482 exact / 643 Tanimoto>=0.85; ChEMBL scan 0 exact / 0 Tanimoto>=0.85 (max 0.7727) | 친화도 0건(leakage reference 전용) | unknown/not asserted | 저비용(기존 cache); 신규 라이선스 확인 필요 | 학술용/명시 commercial license 미확인; affinity 증거 아님 | leakage reference로만 유지 | Leakage reference only; no affinity recovery / Rechecked artifact: 20 files, 10 targets, 1,565,523 ligands; the 15 ChEMBL retained ligand keys have 0 exact and 0 Tanimoto>=0.85 hits (max 0.7727); the 320 recovered-candidate scan has 482 exact / 643 Tanimoto>=0.85 hits across other ligands, and none of the 6 clean/new2 ligand keys is hit. LIT-PCBA is not an affinity source; used only for leakage screening. / LIT-PCBA contains no affinity labels usable for G4. |
| Guide_to_Pharmacology_GtoPdb | OUTSIDE_FROZEN_WHITELIST (proposal only) | out_of_contract_proposal_only_no_application | Database ODbL 1.0; contents CC BY-SA 4.0; downloads require registration/agreement; commercial organisations pay access fees | https://www.guidetopharmacology.org/ / about 200; downloads page returned login | Not acquired; terms/about page only | 0 records acquired | not acquired / no activity ledger built | 미확인(미수집); 정량 친화도 잠재력 있으나 라이선스/등록·유료 접근 선행 필요 | commercial use requires paid access/fee | 높음(등록/동의, commercial fee 가능, ligand/3D mapping 필요) | whitelist 밖(ODbL/CC BY-SA), 등록·요금, provenance/3D 누출 검증 부담 | OWNER_DECISION_REQUIRED; 명시 승인·라이선스 검토 전 수집·반입 금지 | Outside whitelist proposal only; UNKNOWN, no count / No new authority-verified L-IPO/L-257 entry inspected in this run; existing 2026-12-27 terms survey stands. / Not an allowed G4 source under frozen Protocol v2.2. |
| DrugBank | OUTSIDE_FROZEN_WHITELIST (proposal only) | out_of_contract_proposal_only_no_application | Academic license free only for eligible academic users; commercial license paid; Open Data subset includes CC BY-NC 4.0 and selected CC0 | https://go.drugbank.com/ / license page 200; terms endpoint blocked | Not acquired; license/terms page only | 0 records acquired | not acquired / no activity ledger built | 미확인(미수집); 약물-표적 정량 데이터 잠재력 있으나 대부분 라이선스 제한 | mostly restricted/non-commercial or paid | 높음(기관/상업 라이선스, 계정·등록) | Academic/commercial 라이선스 분리, Open subset도 CC BY-NC/부분 CC0 | OWNER_DECISION_REQUIRED; 낮은 우선순위(상업/재배포 제약) | Outside whitelist proposal only; no count / No new open entry or target affinity table verified in this run. / Commercial/license-gated; not allowed under frozen whitelist. |
| BioLiP | OUTSIDE_FROZEN_WHITELIST (proposal only) | out_of_contract_proposal_only_no_application | Free for non-commercial research use (cached BioLiP3 page) | https://zhanggroup.org/BioLiP/ / 200 cached | BioLiP3 page inspected only (not acquired) | 0 records acquired | not acquired / no activity ledger built | 미확인(미수집); 구조 기반 binding annotation 중심으로 정량 Kd/Ki 대규모 부족 가능 | not allowed without separate permission | 중/고(비상업 조건·제3자 집계 provenance·3D mapping) | 비상업 연구 제한, 제3자 데이터 출처 혼재 | OWNER_DECISION_REQUIRED; 낮은 우선순위(정량 affinity 원출처 아님) | Outside whitelist proposal only; no count / No new primary affinity verification performed; BioLiP aggregates ligand-binding records and cannot substitute for primary source. / Aggregator/secondary provenance; no new source invariant evidence. |
| PubChem | OUTSIDE_FROZEN_WHITELIST (auxiliary metadata only) | metadata_auxiliary_only_no_whitelist_change | NCBI policies: US Gov content public domain with attribution; site includes third-party copyrighted content with ownership restrictions | https://pubchem.ncbi.nlm.nih.gov/ / CID 200; policies cached 404 page; SID 400 | PUG REST CID metadata snapshot 2026-12-27 | 2 CIDs verified; 0 affinity records | P0 CIDs 44593548/11413609 metadata verified; SID endpoint errors | 보조 메타데이터만; 새 친화도 원장 0 | case_by_case; third-party rights may restrict | 저비용(이미 2 CID 메타데이터 캐시) | 미국 정부/제3자 혼재 정책, SID API 오류 | AUXILIARY_METADATA_ONLY; whitelist 변경 금지 | Auxiliary corroboration only; no new affinity rows; outside whitelist / CID 44593548/11413609 properties, SID 252826949/251911201, AID 1803038 CSV and synonym/xref pages verified; both show S isomeric keys LURJTMIESA-N/ZETCQYMHSA-N; Ki values mirror BindingDB 145000/13000 nM. / PubChem records are BindingDB-derived; not independent experiments. |
| PDSP | NOT_VERIFIED / OUTSIDE_WHITELIST | do_not_use | Not verified; access page unavailable | https://pdspdb.unc.edu/pdspWeb/ / not_found | Not verified; access page anomaly | 0 records acquired | no data | 미확인(접근 이상) | unknown | 미확인 | 접근/약관 미검증 | REJECT_OR_UNVERIFIED | Not usable; UNKNOWN / No accessible new record; no L-IPO/L-257 primary table found. / Outside whitelist and not verified in this run. |
| Binding_MOAD | NOT_VERIFIED / OUTSIDE_WHITELIST | do_not_use | Not verified | https://bindingmoad.org/ / unexpected_content | Not verified; endpoint anomaly | 0 records acquired | no data | 미확인(접근 이상) | unknown | 미확인 | 접근/약관 미검증 | REJECT_OR_UNVERIFIED | Not usable; UNKNOWN / No accessible new record; site endpoint inaccessible in this run. / Outside whitelist and not verified in this run. |
| HiQBind | OUTSIDE_FROZEN_WHITELIST (not audited) | out_of_contract_proposal_only_no_application | Not verified in this run | https://zhanggroup.org/HiQBind/ / not_attempted | Not audited | 0 records acquired | none | 미확인(미감사) | unknown | 미확인 | whitelist 밖, 미검증 | OUT_OF_CONTRACT; 승인 전 미사용 | Outside whitelist proposal only; UNKNOWN / No new accessible record verified. / Not audited to full extraction; cannot count as eligible. |
| PDBbind | OUTSIDE_FROZEN_WHITELIST (not audited) | out_of_contract_proposal_only_no_application | Not verified in this run; historically academic registration/commercial licensing | http://www.pdbbind.org.cn/ / not_attempted | Not audited | 0 records acquired | none | 미확인(미감사); 과거 academic/commercial 라이선스 | unknown (license terms must be fetched directly) | 중/고(등록·라이선스·3D mapping) | whitelist 밖, 라이선스 미검증 | OUT_OF_CONTRACT; 승인 전 미사용 | Outside whitelist proposal only; UNKNOWN / No new accessible record verified. / Commercial dataset; not allowed under frozen whitelist. |

### Stage 2.5.2 LIT-PCBA 스캔 재검증

- `lit_pcba_chembl_ligands_scan.json`: candidates=15, targets=10, files=20, ligands=1565523, exact=0, tanimoto>=0.85=0, max_tanimoto=0.7727272727272727, sha256=`aac4f90521936175b5b8788275f503a3df36ff6d1da6dc781be625192e43e598`
- `lit_pcba_recovered_ligands_scan.json`: candidates=320, targets=10, files=20, ligands=1565523, exact=482, tanimoto>=0.85=643, max_tanimoto=1.0, sha256=`c5c83b02cbd7d63ce09e68b8f136bedba62679271591d4a853e2788201a03df1`
- clean6 ligand keys checked=5; with LIT hits=0.

## 공개 전문·저장소·보충자료 접근 조사

| route | target | result | evidence artifact | counts as verified |
|---|---|---|---|---|
| publisher PDF/landing (Taylor & Francis) | 10.3109/14756366.2011.573480 | HTTP 403 Cloudflare challenge; full text/table not retrieved; no bypass | paper2012_landmark_pdf_attempt | False |
| Europe PMC / PubMed / CrossRef metadata | 2012 paper DOI 10.3109/14756366.2011.573480 | Metadata and abstract only; 2012 paper title/journal/DOI/PMID verified; abstract names 2a L-257; full text not in OA subset | crossref_doi; pubmed_21740101_summary; europepmc_search | partial (abstract only; not full text) |
| Unpaywall/OpenAlex/Semantic Scholar OA locations | 2012 paper | Bronze publisher PDF only; no repository copy; no open license; OpenAlex/Semantic Scholar have no repository PDF | unpaywall_doi; openalex_doi; semanticscholar_doi | False |
| Institutional repositories / thesis / author manuscript | Kotthaus DDAH / 2012 paper | CAU/PUB repository bot challenge; MACAU OAI 404; DNB SRU 468 records no DDAH thesis; CORE 429; Figshare 404; DataCite/Zenodo/Dryad zero hits; Google Scholar CAPTCHA; ResearchGate 403 | caupub*.html; macau_*.xml; dnb_kotthaus_sru.xml; core_search_retry.json; figshare_search.json; datacite_kotthaus.json; zenodo_title.json; dryad_search.json; google_scholar.html; researchgate_search.html | False |
| Open-access 2009 paper + reviews + patent | L-IPO / L-257 labels and historical values | 2009 PMC XML confirms L-IPO (13)=52±4 µM Ki, L-257 (16) labeled refs, PDB 3I4A; 2024/2016 reviews + US8921421 patent independently label L-257; patent Table 1 gives L-257 Ki 13±2 µM; none gives 145 µM | PMC2746464_ncbi.xml; PMC10958460.xml; PMC6273216.xml; patent_US8921421.html | historical yes; 2012 145 µM row still lacks open full text |
| BindingDB page / PubChem compound pages | BDBM152699 / BDBM141899 / CIDs | BindingDB monomer page 404; PubChem CID/SID/AID mirror confirms Ki 145000/13000 nM and S isomeric keys | bindingdb_monomer_page_141899_html; pubchem_* | mirror only; not independent primary source |

## G4 진입 조건과 판정

| condition | status | evidence |
|---|---|---|
| G4-C1: Frozen contract whitelist: BindingDB_direct CC BY 4.0 + RCSB_PDB CC0 1.0 only; no ChEMBL/other source promotion without owner-approved amendment | **FAIL** | ChEMBL CC BY-SA 3.0 rejected; all other candidates outside whitelist; out-of-whitelist proposal separated and not applied |
| G4-C2: Tier-A Strict direct numeric Ki or Kd with '=', pH 5-9, temp 4-45 C, same-ligand 3D RCSB PDB target contact, zero leakage | **FAIL** | Existing frozen Tier-A independent_eval: Ki 2/200, Kd 0/200; recovered two rows are CONFLICT source-invariant rows and dev-only; ChEMBL 0 clean |
| G4-C3: Minimum 200 independent_eval Tier-A records per assay type | **BLOCKED_HARD_MIN_NOT_MET** | Ki 2/200 (shortfall 198), Kd 0/200 (shortfall 200); official K=101 unchanged |
| G4-C4: Row-level key verification fail-closed: provided InChIKey, raw CXSMILES/RDKit, CCD ideal, PDB coordinates, PubChem mirror all MATCH before promotion | **FAIL** | 410527 and 410529: provided UHFFFAOYSA-N vs S keys LURJTMIESA-N/ZETCQYMHSA-N; raw \|r\|; verdict CONFLICT for both |
| G4-C5: Primary source identity/numbering/label verification; no promotion from abstract alone when full text missing | **UNKNOWN** | 2012 publisher full text blocked (403); no repository copy; 410527 1d/(8) primary numbering UNKNOWN; 410529 2a/L-257 MATCH via abstract+patent |
| G4-C6: Alternative public source actual sample verification within frozen whitelist without IC50 substitution or count inflation | **FAIL** | ChEMBL 15 groups all binding-site flagged and license rejected; BindingDB recovered clean6 (2 new) both source-conflict and dev-only; PubChem is BindingDB mirror; other 11 sources not eligible/verified |
| G4-C7: Non-sealing / zero network / zero torch; locked_v1 absent; all 5 claim flags false; G4/G6 BLOCKED | **PASS** | locked_v1_exists=False; claim_flags all false; no training/docking/inference/sealing performed |

## 출처 접근 기록

| artifact | group | status | license/terms | path/sha |
|---|---|---|---|---|
| bindingdb_raw_archive | BindingDB | cached earlier; SHA-256 verified locally | direct curated records CC BY 4.0; attribution required | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/BindingDB_All_202612_tsv.zip` (`35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c`) |
| bindingdb_monomer_page_141899_html | BindingDB | HTTP 404 error page cached; not a positive source | n/a (error page) | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/bindingdb_monomer_141899.html` (`64b302e49f2a7be6a5967e0ce04f00706829d8e3d72c71c8ade876adb1b34eb7`) |
| pmc2746464_ncbi_xml | Paper2009_PMC2746464 | 200 via NCBI E-utilities; cached | open-access author manuscript/full text; reuse with attribution | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/PMC2746464_ncbi.xml` (`fbecc62adedbdf0e7b740b11269ceb119b6eb0b6a0894e97939b6db5839cff03`) |
| pmc2746464_pmc_html | Paper2009_PMC2746464 | reCAPTCHA challenge page; no article content | n/a | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/PMC2746464_pmc.html` (`dbe57a33286e67e21cf0abe5d1ab970b98e625da506c796a5331673178d0befd`) |
| paper2012_landmark_pdf_attempt | Paper2012_publisher | HTTP 403 Cloudflare challenge in session; no full text saved | publisher paywall; not open license | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/paper2012_landmark_pdf.attempt.txt` (`ef8d376f2d327820ebe6e5e65908b65e745a07061a1b219fa8eb0ba8cfd3cde4`) |
| crossref_doi | Paper2012_metadata | 200 cached | open bibliographic metadata (Crossref) | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/crossref_doi.json` (`0eb256571c7781d122ac438bca20ac75b208686ed58369a3c11bd987a4b24384`) |
| pubmed_21740101_summary | Paper2012_metadata | 200 cached | PubMed metadata; abstract view | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubmed_summary.json` (`097cdfb1e8cceade87b44001a26798bc202172d6d1cde8028b6b3c1b396c0e5a`) |
| openalex_doi | Paper2012_metadata | 200 cached | CC0 metadata | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/openalex_doi.json` (`f0a7fbcefba9e4aee9142f215b83ce8a37f1ac74e32589ac9a983da45ffb0ff8`) |
| unpaywall_doi | Paper2012_metadata | 200 cached | bronze publisher PDF; no open license | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/unpaywall_doi.json` (`d730ec8814fe4dbad2dd645d19497f428cb89d031afa0386817c0076eaeaa4c6`) |
| europepmc_search | Paper2012_metadata | 200 cached | Europe PMC metadata | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/europepmc_search.json` (`eb442578e18a2d498e67ab50f5a059372d448c02fd2c59daec4ea9f2a8bbee38`) |
| pubchem_cid_44593548_props | PubChem | 200 cached | PubChem public data; auxiliary identity evidence only | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_props_44593548_2d.json` (`b616054577fbfd5b2a907de98cf2ed96bd29adbf4eba607ac2b0518ed0ddf9fd`) |
| pubchem_cid_11413609_props | PubChem | 200 cached | PubChem public data; auxiliary identity evidence only | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_props_11413609_2d.json` (`92743d978746e85fc273380b54c93c23ad16bb6eaaf32703e7380ee0ebae0255`) |
| pubchem_sid_252826949 | PubChem | 200 cached | PubChem public data; auxiliary identity evidence only | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_sid_252826949.json` (`1c390d41baed0975dfd4f71caf3f31c368caad3af07a69ad5f59df6de291879a`) |
| pubchem_sid_251911201 | PubChem | 200 cached | PubChem public data; auxiliary identity evidence only | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_sid_251911201.json` (`c8bf8155938cbe3cbc5d66b69e95aaf99f1c20f26f2e90007ef4cc3eb14a3596`) |
| pubchem_aid1803038_csv | PubChem | 200 cached | PubChem public data; auxiliary identity/affinity mirror | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_aid1803038_csv.csv` (`cc7ed46c73c445f6d5619995eed267b54235363c807870e8d5a6522a23144631`) |
| pubchem_aid1803038_summary | PubChem | 200 cached | PubChem public data | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_aid_1803038_summary.json` (`4d44fa490676397814dee0a6747298196f8871de7c0e94c70a5b1677e91a2f58`) |
| pubchem_synonyms | PubChem | 200 cached (two files) | PubChem public data | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_synonyms_44593548.json` (`ab0ff443f15ef5230dca78c35d44158612f28b4995013c5e731582a2cc275267`) |
| pubchem_view_pages | PubChem | 200 cached (CID 44593548 and 11413609) | PubChem public data | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_view_cid11413609.json` (`a9acf3f8a171fb57f27dc0578a394e84dc22a1b97a1b307a8179af2d04e3759d`) |
| pubchem_xrefs | PubChem | 200 cached (4 files) | PubChem public data | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubchem_xref_patent_11413609.txt` (`b158497018433be6d4cb6ae7d1105661811489b7e2e7285a47f15ad462f183d5`) |
| patent_us8921421_html | Patent_US8921421 | 200 cached | US patent public record (public domain government document); Google Patents page terms apply to presentation | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/patent_US8921421.html` (`e0f4d024cf60439623831dd2beab9b0176844c088892610ece476a6a99f24eb6`) |
| patent_us8921421_pdf | Patent_US8921421 | 200 cached; PDF is image-only (pdftotext returns 9 chars) | US patent public record | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/uspto_patent_US8921421.pdf` (`b702e5142839106fbf094318ca1fbbde016626b037ff1326d0ee3e4e315b056a`) |
| pmc10958460_review | OpenAccessReviews | 200 cached | open-access review; cite source | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/PMC10958460.xml` (`e6d11a20a3bd927a5a1068a7db284feea77c483ba09220d769c77655ea3ec6f6`) |
| pmc6273216_review | OpenAccessReviews | 200 cached | open-access review; cite source | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/PMC6273216.xml` (`456f3a4ca08de2fa551a6dd0eda437c8a6467faa20ffb5e9f8f56504ef0b1362`) |
| pubmed_19013076_2008 | OtherPubMedRecords | 200 cached | PubMed record/abstract | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubmed_19013076.xml` (`519b170135ac9428cf88f771a70a6427f0758d0f375b06cf4fa7baaa839c5f9b`) |
| pubmed_19663506_2009 | OtherPubMedRecords | 200 cached | PubMed record/abstract | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubmed_19663506.xml` (`7142f71e9c1fefda297f7420e946da9d3dab2e2dea80f9bf3cc22f66ce691162`) |
| pubmed_17273169_2007 | OtherPubMedRecords | 200 cached | PubMed record/abstract | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/pubmed_17273169.xml` (`57c3d5558dd094a4913096503b83fbeca6efe2b6eb8f1071db3421194d6f4c77`) |
| openalex_works_search | RepositorySearch | 200 cached (several OpenAlex query files) | CC0 metadata | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/openalex_ddah_title.json` (`52d900b395d4b95a316f1e4fadcfe8b625af7f2eb2ffb5a24751472b83833651`) |
| openaire_search | RepositorySearch | 200 cached (several queries) | metadata | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/openaire_ddah.json` (`29e8ce47c13f590e9714682ee512783baf0696461f11e161bcb8ce98ad05839c`) |
| semantic_scholar_doi | RepositorySearch | 200 cached | metadata | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/semanticscholar_doi.json` (`9df2ddb0db730e1da033aa1f8c74c188d46e7acac0590db5d3727469cbd3fdb5`) |
| datacite_search | RepositorySearch | 200 cached; total=0 | metadata | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/datacite_kotthaus.json` (`d5262bd67a6a2bc6e7ac02163bef12446ceca5511e17cfd678de95d1ccc3f9cd`) |
| zenodo_search | RepositorySearch | 200 cached; total=0 | metadata | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/zenodo_title.json` (`20849ca6b6b92d949cc80763e92d2f0a5dee9c06397d68d5f11f5ad50badb724`) |
| dryad_search | RepositorySearch | 200 cached; no matching dataset | metadata | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/dryad_search.json` (`e2ad50d0526afc10c2dc14cfd0be04819fa07213a8adccfa1b281b7bd7ba9e41`) |
| figshare_search | RepositorySearch | HTTP 404/endpoint error cached | n/a | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/figshare_search.json` (`d5aaf4485ebb672cf1f48ac3feea4f7306ded9a9fcf0afded02a5082ebfe9cde`) |
| cau_pub_repository | RepositorySearch | reCAPTCHA bot check HTML (home and search pages) | n/a | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/caupub_home.html` (`7ef424e00783632ca5dff7ff2272ccac7ccd2eca7cabff6d2c5864cba05645be`) |
| macau_oai | RepositorySearch | HTTP 404 error page cached | n/a | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/macau_oai.xml` (`9bba8d741dc0075b6ae5f5aca9127470d59af8acfeece5ca8775b8b19c0c42e5`) |
| dnb_sru | RepositorySearch | 200 cached; 468 records | metadata | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/dnb_kotthaus_sru.xml` (`dc69d472ab3273b6ef5e5127b1814cc0290647b170f6226d86f4bdee828f1e83`) |
| google_scholar_and_researchgate | RepositorySearch | Google Scholar CAPTCHA/verification; ResearchGate HTTP 403 | n/a | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/researchgate_search.html` (`a527811518642cfe18a6d7d1719ca0918fd3e0b7eba067d01df76d5179d7c966`) |
| core_search | RepositorySearch | HTTP 429 Too Many Requests cached | n/a | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources/core_search_retry.json` (`3c06ef46d95dfe12a292f9e2e730b08b7bcc25ab318da24d6f14f6cfb858a011`) |

## 한계와 미해결

- 2012 primary article full text/table could not be retrieved: publisher returned HTTP 403 Cloudflare; no open repository/author manuscript/supplement found; abstract alone used only for 2a=L-257 identity, not for 1d.
- PubChem records are BindingDB-derived mirrors and do not constitute independent experimental provenance; used only for identity/value cross-check.
- CCD/PDB coordinates confirm tetrahedral S, but cannot independently prove which in vivo/in vitro salt/protonation or historical 1d numeric label; all provided InChIKeys omit stereochemistry.
- ChEMBL 15 groups retain prior binding-site leakage flags and CC BY-SA 3.0 contract ineligibility; no new eligible count from ChEMBL.
- Alternative sources listed outside frozen whitelist are UNKNOWN/proposal-only; no whitelist change or data promotion is authorized.
- Two rows remain candidate DEV-only after CONFLICT; even best-case 2 more Ki would only reach 4/200 Ki and leave shortfall 196; official count does not change.

## 재현 명령

- `python3 benchmarks/docking_search_v2/step11_stage2_5_4_w1_p1_source_verification_audit.py`
- `python3 -m pytest -q tests/unit/test_step11_stage2_5_4_w1_p1_source_verification_audit.py`
- `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_4_w1_p1_source_verification_audit.py tests/unit/test_step11_stage2_5_4_w1_p1_source_verification_audit.py`
